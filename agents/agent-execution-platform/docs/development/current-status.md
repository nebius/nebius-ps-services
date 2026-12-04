# Development handoff

Agent Execution Platform is a work in progress. Continue development from this
checkout with an ordinary coding session or `$implement`; a retained SDLC run,
coordinator, watcher, or historical worktree is not needed to edit this project.

## Development retry policy

Ordinary AEP/ASA implementation has no fixed count of validation runs. The
inherited three-attempt workflow cap is retired, including the specialist
frontend and login checks. Preserve their failed results and required acceptance
criteria; the historical count does not require a one-run extension to continue.

Each repair needs evidence and a materially different, falsifiable hypothesis.
Use the current troubleshooting budget per distinct issue, retaining consumed
repair attempts across sessions. Diagnostic observations and ordinary validation
runs are not automatically repair attempts. Explicit user limits, resource
safeguards and authorization boundaries still apply. An exhausted issue remains
blocked while independent work continues; do not reset its repair history.

## Stabilized development baseline — 2026-12-03

The agreed sequence is baseline readiness first, then continued implementation
with `$implement`. The existing component layout is retained: application Python
under `src/ai_support`, independent `deployment` tooling, the `frontend`, and
`tools/design-validation`. No package rename or repository re-scaffold is needed.

The baseline includes persistent AEP/ASA navigation in one session/project shell,
bounded approval-body admission before database locks, corrected deployment
schema packaging, and a pure deployment resource ownership normalizer. The
normalizer is a compiler component, not a complete renderer, installer or apply
path. Agent draft persistence and saved-draft revision UI are available, alongside
tenant/project model draft metadata. Activation, execution and ASA case workflows
remain pending.

Run `make sync` followed by `make check-offline`. Setup installs all three Python
locks and both npm locks. The portable gate covers application/deployment tests,
installed sdist-to-wheel consumers, frontend checks/build and design/tooling
validation. Local test evidence is 2,572 application tests, 66 deployment tests,
399 frontend tests, 54 design-tool tests and 17,358 design assertions. Review
found and repaired central dynamic-namespace and empty-List ownership edges;
their negative controls failed before repair and pass afterward.

The Playwright check used synthetic API responses to exercise shared navigation,
explicit scope, a 390px viewport, keyboard activation and logout. It does not
qualify actual authentication, infrastructure or complete accessibility.

## Remaining implementation and qualification

The current W-01 increment exposes the authorized release profile catalog and
AEP previews. Users explicitly select a project and can inspect nine profiles or
Custom; selection stores no agent and starts no work. Focused catalog tests cover
current authority, bounded pages, invalid/foreign cursors and stale UI results.
Real local HTTPS/PostgreSQL trials verify complete listing, revoked grants,
suspension and no authoring side effects. See the
[profile catalog guide](agent-profile-catalog.md) for commands and proof boundaries.
The [draft API](agent-drafts.md) now stores immutable revisions with current
authority, atomic retries/CAS and bounded listing. Fourteen local PostgreSQL/API
checks pass for drafts and catalog access. The WebUI lists and edits saved draft
purpose while preserving capabilities, current scope and explicit retry timing.
The final frontend run passes 495 tests, including path-identity and
uncertain-create guards; the shared client/UI subset passes 124 cases.
Production build and type checks pass. A synthetic API Playwright trial covers
save, navigation, narrow layout, keyboard order and sign-out. New-agent creation
in the UI, configuration checks and activation remain pending.

The pure [agent configuration compiler](agent-configuration.md) resolves exact
release and deployment references without defaults; 45 new and 36 existing
compiler tests pass. It does not authenticate or activate configuration, and
cannot replace current model/tool grants or runtime admission.

The [model draft workflow](model-connection-drafts.md) stores both ownership scopes in
immutable revisions with current heads and exact CAS/replay. Twenty-one model
and tenancy checks pass, including controlled concurrent commit waiters. The
migration preserves existing metadata and rejects unreconstructable active
history. The WebUI creates and revises these references for explicit tenant/project
owners independently of agent permissions. Credential, grant and provider
qualification workflows remain pending. Uncertain creates retain an opaque
session-owned marker across navigation and refresh; validated late success can
resolve only its own marker. The guard ends with the in-memory session client,
and matching list rows are not receipt evidence.

The [release verifier](release-manifest-verification.md) authenticates original
manifest bytes with independent trust policy and pinned Cosign. Role artifacts
use this same verifier before safe-file/digest checks. The combined compiler,
foundation and manifest suite passes 113 tests under OS network denial,
including real native signing and composed verification. Artifact evidence,
signed desired-state import, deployment activation and Linux execution remain
separate qualification obligations.
The composed [inventory verifier](release-inventory.md) additionally authenticates
catalog/schema bytes and declared workload/artifact/build closure; 33 focused
checks pass, including native composition. Artifact payload/evidence bytes remain
outside that inventory proof. The composed
[payload verifier](release-artifacts.md) now covers supplied blobs and retained
OCI descriptor bytes, declared platform identity and chart archive binding.
Forty-four focused tests pass, including actual signature composition with
networking denied. Archive contents, evidence and runtime qualification remain
separate.
The [evidence byte binder](release-evidence.md) additionally checks signed
references, subject/kind/license rules and exact report/SBOM files. Twenty-seven
tests pass, including native composition. Individual evidence signatures and
qualification claims still need their authoritative verification contracts.

The [federation draft API](federation-drafts.md) reserves callbacks and revises inert
metadata under an explicit deployment-approved profile catalog. Thirteen focused
tests and a 221-case combined regression pass; candidate edits preserve active
login snapshots. Credential staging, connection testing and activation remain
pending.

Synchronous transaction stages for draft/project/access/approval/authentication
requests now use the existing thread pool. Real HTTPS regressions reproduce
database lock waits while independent requests remain responsive. Focused API
checks pass 39 cases, access passes the original 16 plus one contention case,
and authentication passes 368 regressions plus four contention/rotation trials.
These retain authority serialization and atomic rollback; they are not throughput
or deployment qualification.

- Complete the remaining W-01 foundation and its acceptance before progressing
  into W-02 durable Runs and support intake. The canonical implementation plan
  remains the sequencing authority.
- Complete the login acceptance check under the development retry policy above.
  The complete specialist lane passes 453 results. Preserve failed evidence;
  the portable checks above do not replace the separate login gate.
- `make check` includes Docker/local-network integration. Its fixtures require
  separately prepared pinned images. `make prepare-domain-fixture` now builds the
  combined local image from pinned public inputs; protected exact-image receipts
  work across equivalent source copies. All 24 preparation guards and nine
  unchanged domain oracle cases pass. A new clean host still needs explicit
  preparation; these local results do not qualify deployment or other architectures.
- Complete archive-content and release-evidence verification, full compiler/renderer wiring, live
  ownership/UID rechecks, installation and cloud/runtime qualification. No
  deployment or hosted CI execution was performed in this baseline pass.

The frontend production build currently warns about its approximately 621 kB
minified main JavaScript chunk. It builds successfully; route/schema loading can
be revisited as real workflows are implemented.

## Consolidated work

The checkout contains the delivered foundations and the newer backend,
frontend, login, contract, and test changes recovered during consolidation.
Existing branch changes were preserved. Superseded prototypes were not copied
over their newer replacements. The consolidation leaves changes uncommitted
for review.

Useful unfinished design material is retained in [archive](../../archive/README.md).
Those documents are proposals, not implemented features or executable test
inputs. Historical workflow receipts and recovery copies remain private and
are not product dependencies.

## Validation boundaries

- Complete specialist acceptance passes 453 results across 286 unique vectors,
  including backend, frontend, generators, installed artifacts and documentation.
  This qualifies the local contract foundation, not provider execution.
- Login's frozen rerun passes its component/profile/cache gates, 2,851 inherited
  backend tests, 22 frontend tests, 66 deployment tests and all 33 inherited
  real-network OIDC cases. Its login runtime then exposed an oracle assumption
  that a newly enrolled principal must start at revision one; the contract and
  product permit zero. The oracle now compares session metadata with the
  independently observed principal revision while retaining fixed seeded values
  and no-authority checks. Those runtime cases now pass; the next failure was the
  missing federation reservation API, now repaired with focused proof. A new
  frozen full lane includes the product repair and explicit platform-policy setup.
  That candidate passed all 167 connection-policy cases, then stopped in identity
  fixtures. Forty-six setup failures share one helper that inserts empty initial
  snapshots; a separate historical-upgrade case supplies incomplete prior
  connection/profile metadata. Migration 8 rejects both when capturing immutable
  history. Both prerequisites are now repaired: all original 57 identity cases
  and two new historical guards pass. Retained/current federation schemas are
  identical; the sparse producer was already invalid under its own contract.
  A bound wrapper declares complete records before invoking unchanged historical
  migration/seeding; original assertions and the sparse producer remain intact.
  Its malformed records now also prove atomic migration rejection. A fifth
  frozen full lane has passed connection and identity components; full login
  runtime acceptance remains pending.
  Earlier failed attempts remain historical evidence.
- Five recovered prompt-cache regression cases pass against this checkout,
  covering non-finite values, inherited properties, and detached results from
  frozen input. Two expected error strings were reconciled to the current API.
- Migration and skill tests do not establish deployment, production readiness,
  or end-to-end AEP acceptance.

Long acceptance checks run from independently captured source copies so that
implementation can continue in this checkout. Each copy remains unchanged for
its check, with a recorded manifest; results qualify only that exact candidate.
Later source changes need their own relevant checks. Failed candidates and
results are preserved, and fixture repairs create a new candidate.

## Continue in a new session

Read the project README, requirements, design, and current diff. Select one
bounded unfinished feature, inspect its code and existing tests, and implement
it in this checkout. Use optional workers only for independent, clearly owned
changes. Resolve the outstanding login validation findings before describing
that integration as complete. Apply the development retry policy above
and preserve any separately requested user limits.

Archive notes may be revised or removed when the associated design decisions
are resolved. Do not revive old workflow identities, trial state, or incomplete
test harnesses as prerequisites for ordinary development.
