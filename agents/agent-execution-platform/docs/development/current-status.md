# Development handoff

Agent Execution Platform is a work in progress. Continue development from this
checkout with an ordinary coding session or `$implement`; a retained SDLC run,
coordinator, watcher, or historical worktree is not needed to edit this project.

## Stabilized development baseline — 2026-12-03

The agreed sequence is baseline readiness first, then continued implementation
with `$implement`. The existing component layout is retained: application Python
under `src/ai_support`, independent `deployment` tooling, the `frontend`, and
`tools/design-validation`. No package rename or repository re-scaffold is needed.

The baseline includes persistent AEP/ASA navigation in one session/project shell,
bounded approval-body admission before database locks, corrected deployment
schema packaging, and a pure deployment resource ownership normalizer. The
normalizer is a compiler component, not a complete renderer, installer or apply
path. Agent creation/execution and ASA case workflows remain explicitly pending.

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

- Complete the remaining W-01 foundation and its acceptance before progressing
  into W-02 durable Runs and support intake. The canonical implementation plan
  remains the sequencing authority.
- Preserve the earlier specialist/frontend and login full-acceptance limits;
  the checks above neither reset their budgets nor close those gates.
- `make check` includes Docker/local-network integration. Its fixtures require
  separately prepared pinned images; the domain-storage fixture still references
  a host-local image without a reproducible build owner. Make that fixture
  reproducible before claiming clean-runner or full integration readiness.
- Complete signed-release verification, full compiler/renderer wiring, live
  ownership/UID rechecks, installation and cloud/runtime qualification. No
  deployment or hosted CI execution was performed in this baseline pass.

The frontend production build currently warns about its approximately 590 kB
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

- The specialist-agent backend increment previously recorded 278 passing
  results and 126 passing regression tests.
- The specialist-agent frontend and login work are partial implementations.
  Their last full validation attempts did not establish a complete pass. The
  migration did not reset or spend additional attempts under the earlier
  explicit three-attempt limits.
- Five recovered prompt-cache regression cases pass against this checkout,
  covering non-finite values, inherited properties, and detached results from
  frozen input. Two expected error strings were reconciled to the current API.
- Migration and skill tests do not establish deployment, production readiness,
  or end-to-end AEP acceptance.

## Continue in a new session

Read the project README, requirements, design, and current diff. Select one
bounded unfinished feature, inspect its code and existing tests, and implement
it in this checkout. Use optional workers only for independent, clearly owned
changes. Resolve the outstanding frontend and login validation findings before
describing those features as complete; preserve any explicit validation limits
until they are changed by the user.

Archive notes may be revised or removed when the associated design decisions
are resolved. Do not revive old workflow identities, trial state, or incomplete
test harnesses as prerequisites for ordinary development.
