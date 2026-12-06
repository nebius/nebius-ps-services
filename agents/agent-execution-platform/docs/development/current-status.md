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

The agent-disable API and WebUI control now clear the active head while retaining
immutable revisions. Exact revision/digest CAS, current authority and atomic
receipt storage prevent stale commands and partial state; saving later edits leaves
the agent inactive. The editor requires unsaved edits to be resolved and checks
exact responses, retry timing and scope. Eighteen native draft/API cases plus two
additional commit-wait trials pass, alongside 51 saved-draft component cases and
the full 562-test frontend gate, lint, formatting, types and build. Installed-wheel
route registration also passes. Active heads and timing gates are declared test
fixtures. No new browser, runtime dispatch-stop or admitted-effect reconciliation
proof is claimed; see the [draft guide](agent-drafts.md).

The shared draft editor now supports requested public-web, work-file,
isolated-code, external-change, project-memory and background-eligibility
Safeguards. Review separates requested ceilings from unchecked effective access;
saving grants nothing and starts no work. Code-off clears its networking requests
with an explicit disclosure. The final frontend gate passes 547 cases across
14 files, lint, formatting, types and build. No updated browser trial is claimed;
eligible capability catalogs, configuration checking and activation remain open.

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
purpose, resource/budget references and finite model-call, cost and duration limits
while preserving other settings, profile provenance, current scope and explicit
retry timing. Configuration values remain unchecked draft intent.
The earlier frontend run passed 495 tests, including path-identity and
uncertain-create guards; the shared client/UI subset passes 124 cases.
Production build and type checks pass. A synthetic API Playwright trial covers
save, navigation, narrow layout, keyboard order and sign-out. New-agent creation
is now available from profiles or Custom, with explicit resource/budget references
and usage limits, no optional capability grants, and session-scoped uncertain-create
protection. Its new focused suite passes 30 cases; the final frontend gate passes
533 tests, lint, formatting, types and production build. A synthetic API Playwright
trial covers Custom creation, keyboard save, narrow layout, navigation/reopening
and sign-out. A later browser-to-database trial passes Custom and General-profile
creation, revision, navigation/reload with explicit project selection, narrow
layout and sign-out against actual HTTPS/PostgreSQL. SQL independently confirms
immutable revisions, profile provenance and no execution effects; authentication
and static-file delivery are declared fixture setup. Capability selection,
configuration checks, activation and full authoring acceptance remain pending.
Saved-configuration editing adds nine regression cases and passes the full
542-test frontend gate, lint, formatting, types and production build. It retains
other settings, profile provenance and immutable retry requests. These controls
have component coverage; earlier browser trials qualify their declared scope.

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
OCI and HTTPS chart archives additionally receive bounded in-memory gzip/tar
structure and signed `Chart.yaml` identity checks. This does not extract or
render charts, verify their dependency archives, or qualify execution/evidence.
The final chart/payload/evidence/compatibility aggregate passes 175 cases without
skips, including native signature composition, and the installed consumer passes.
Dependency archives, complete archive contents, evidence and runtime qualification
remain separate.

The [deployment selection compiler](deployment-selection.md) now derives enabled
workloads and deterministic closed recipes from explicit profile/manifest/catalog
inputs, checking exact digests and operator/site consistency. The deployment suite
passes 166 tests, including 52 explicit candidate instance-binding cases, and its
installed sdist-to-wheel consumer passes for selection and binding. The binder
checks exact family/version choices, dependency closure, profile/operator/site
targets, values bytes and immutable output. These structural checks use unsigned
synthetic inputs and never qualify apply or runtime. Complete instance graph
expansion, release-verifier composition and rendering remain pending.
The candidate graph composer adds complete selected-recipe coverage, one-to-one
site coverage, single-instance multiplicity, every expanded prerequisite, phase
order, cycle rejection and release-coordinate collision checks. Its 22 focused
cases and the full 188-test deployment regression pass. The isolated sdist-to-wheel
consumer also passes with 27 explicit baseline instances. Target/worker-role expansion, retained builds,
authentication, rendered ownership and apply/runtime qualification remain open.

The first [foundation chart](../../deploy/charts/aep-foundation/README.md) now
renders five explicit static namespaces and their quotas, with closed values and
protected-namespace, release-binding and quota checks. Twenty native Helm 4.3.2
tests pass on the local host, including strict lint, deterministic rendering,
packaging, structure inspection and ownership-normalizer composition. The latter
first failed because the normalizer incorrectly confined foundation quotas to
control; its source now admits the approved static namespace set while rejecting
foreign and project namespaces. Forty-six planner cases and the full 197-test
deployment regression pass, as does the updated installed-wheel consumer.
The normal developer gate includes chart verification. CI acquisition pins the
official Linux amd64 checksum and passes static workflow validation; hosted CI,
cluster installation, live ownership/retention and runtime readiness are not
claimed by these local checks.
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
- The complete login acceptance and specialist lanes now pass their declared
  local boundaries. Preserve failed evidence and run the relevant gate for later
  changes; portable checks do not replace these separate acceptance lanes.
- `make check` includes Docker/local-network integration. Its fixtures require
  separately prepared pinned images. `make prepare-domain-fixture` now builds the
  combined local image from pinned public inputs; protected exact-image receipts
  work across equivalent source copies. All 24 preparation guards and nine
  unchanged domain oracle cases pass. A new clean host still needs explicit
  preparation; these local results do not qualify deployment or other architectures.
- Complete archive-content and release-evidence verification, full compiler/renderer wiring, live
  ownership/UID rechecks, installation and cloud/runtime qualification. No
  deployment or hosted CI execution was performed in this baseline pass.

The frontend production build currently warns about its approximately 630 kB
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
- The final frozen login `all` lane passes all 85 stages: all four component
  groups and inherited profile/cache gates, 3,220 backend tests without native
  signing skips, 22 frontend foundation tests, 66 deployment tests, all 33
  inherited OIDC network cases and all 51 login runtime cases. Both transaction
  expiry cases wait for real five-minute boundaries. Documentation lint,
  links/topics, source stability, image cleanup and snapshot cleanup pass.
- Earlier login failures exposed incomplete identity setup, the missing
  federation reservation API, formatting/types, missing native signing input and
  stale documentation tool bindings. Repairs retain all 669 original case
  identities, historical producer bytes and required criteria. The driver now
  admits only a canonical verified private Cosign copy; the linter binding uses
  the current Node binary and canonical ordering of unchanged package files.
  Earlier failed snapshots and diagnostics remain retained. These local results
  do not qualify federation activation, production or the full W-01 package.
- Five recovered prompt-cache regression cases pass against this checkout,
  covering non-finite values, inherited properties, and detached results from
  frozen input. Two expected error strings were reconciled to the current API.
- Migration and skill tests do not establish deployment, production readiness,
  or end-to-end AEP acceptance.

Long acceptance checks run from independently captured source copies. Each copy
remains unchanged for its check, with a recorded manifest; results qualify only
that exact candidate. The login `all` gate also verifies its originating checkout
at completion, so keep its scoped source unchanged until it exits. Independent
fixture trials can run without modifying that source. Later source changes need
their own relevant checks. Failed candidates and results are preserved, and
fixture repairs create a new candidate.

## Continue in a new session

Read the project README, requirements, design, current diff and durable checkpoint
to recover the full remaining accepted objective. Select a bounded unfinished
feature, inspect its code and existing tests, and implement it in this checkout.
After its checks, review and alignment, reassess the remaining scope and continue
the next ready authorized feature in the same active session. A bounded feature
is a work unit, not a reason to stop the broader request or require another
`$implement --continue` prompt. Honor an explicit user scope or stop limit.

Use optional workers only for independent, clearly owned changes. Preserve the
qualified local login boundary and rerun its relevant checks when affected.
A local blocker leaves independent work eligible. Apply the development
retry policy above and preserve separately requested user limits. At a genuine
stop, checkpoint the broader objective, completed and remaining work, and the
actual blocker or binding limit without claiming whole-project completion.

Archive notes may be revised or removed when the associated design decisions
are resolved. Do not revive old workflow identities, trial state, or incomplete
test harnesses as prerequisites for ordinary development.
