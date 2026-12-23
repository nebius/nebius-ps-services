# Code Review Quality Rubric

Use this reference for neutral, evidence-based code reviews. Apply it with
judgment: focus on high-conviction findings, realistic failure modes, and
concrete simpler shapes that preserve behavior.

## Core Standard

Review the current local branch, local diff, changed files, module, repository
area, or provided patch for bug risk and implementation quality. Infer language,
tooling, build commands, test commands, and architecture from repository
evidence instead of assuming a stack-specific norm.

The review should be direct but neutral. Critique the code and the risk, not
the author. Do not flag personal style preferences unless the repository has a
documented standard.

## Review Modes

Choose the narrowest mode that satisfies the user's request.

- Diff review: for a pull request diff, patch, branch comparison, staged
  changes, or uncommitted changes. Focus on changed behavior, regressions,
  tests, compatibility, reliability, security-adjacent risk, and maintainable
  implementation.
- Module review: for a package, service, command, component, or feature area.
  Focus on boundaries, data flow, public interfaces, ownership, dependency
  usage, tests, and operational failure paths.
- Baseline review: for a full repository or subsystem health review. Focus on
  architecture, dependency posture, test strategy, operational readiness,
  maintainability, and systemic risk.
- Release-readiness review: when the user asks whether code is safe to ship.
  Focus on CI, rollback, observability, compatibility, migrations, feature
  flags, and operator procedures. Use `review-pr` for GitHub PR readiness.

If the user names a GitHub PR by number, URL, or current branch, route its
orchestration to `review-pr` even when the request asks for bugs, regressions,
tests, or code quality. A parent-owned create-pr/review-pr call may delegate
analysis of that frozen complete diff here; accept it read-only and return
findings without routing back to the parent or taking over GitHub readiness.

## Intent and scope

Read the original request, problem, plan, acceptance criteria and relevant
decisions supplied by the user or parent. For each affected project locate the
root, applicable trusted instructions (including `AGENTS.md`), accepted
`docs/requirements.md`, `docs/design.md`, project docs and existing tests
when available. Use the accepted base to understand existing users. Compare
candidate changes to that baseline. A matching edit to a test or document alone
cannot establish approval for changed behavior.

Before evaluating the implementation, summarize the actor, problem, goal,
observable acceptance check and preserved contract. Cite the basis. Label
inference, conflicts and missing evidence. A clear requirement can suffice
without every document. If ambiguity changes the verdict, ask one focused
question or return it to the parent and continue independent checks.

## Match the reviewed and tested versions

Give each input a short key backed by a reproducible identity. Separate what
changed from what was executed. Scope includes relevant modes, deletions,
renames, test inputs, dependencies, generated files and configuration. Inspect
manifests, lockfiles, permissions and build, CI or release scripts when they
affect behavior. Record safe identifiers only. A branch name, dirty flag or file list alone is weak
evidence.

| Request | Freeze and validate |
| --- | --- |
| Staged | Pin HEAD or the empty base and the complete index manifest, for example a digest of `git ls-files --stage -z` from the root. Inspect `git diff --cached`. Test an isolated, verified materialization of that index. Exclude unstaged corrections and untracked overrides. |
| Unstaged | Compare the index with tracked worktree bytes. Identify the actual worktree tested, including staged context. Attribute only the requested delta. |
| All local changes or selected files | Pin the comparison point and a manifest of paths, types, modes and content hashes for relevant tracked and in-scope untracked inputs. Record exclusions and any out-of-scope dependencies. |
| Branch, commit or delegated diff | Record exact base and head IDs, comparison method and resolved merge base if used. Validate the requested tree. A synthetic merge, CI build or installed copy has its own identity. |
| Patch or supplied snapshots | Pin content digests and the intended base. For execution verify the resulting tree or provided complete candidate. A fragment supports inspection only. |

For a trusted ordinary index, one option is `git checkout-index --all` with
`--prefix` set to a new private directory ending in a slash. Omit `-u`.
Verify the export against the frozen entries before running anything. Consider
unmerged stages, intent-to-add entries, sparse paths, submodules, links,
line endings, filters and missing dependencies. Never run untrusted filters.
Confirm the test resolves code and dependencies from the intended locations,
including imports, built artifacts and caches. A matching checkout may be
used only when equivalence of all relevant inputs is demonstrated.

Use trusted tools. Run untrusted candidate code only in permitted isolation
without operator credentials, private homes, live access or writable trusted
paths. A temporary directory alone offers no such protection. Never stash,
reset, stage, switch branches or overwrite edits to manufacture equivalence.
Use no-write checks and remove only exact owned temporary artifacts. Preserve
the original index and worktree in report-only mode, including pre-existing
dirty and untracked inputs. Never undo concurrent changes.

For every result give the target key, actual tested key, method, conditions,
outcome and limit. Identify any test-only overlay separately. Compare matching
conditions and recheck identities around each check and at handoff. On drift,
discard affected conclusions, preserve earlier evidence with its old identity
and review the new scope if authorized. A changed delegated base or head needs
a fresh complete review from the parent. If a safe exact test is unavailable,
report the gap and smallest resolving check. Keep unrelated runs diagnostic.
Never claim the target passed or auto-fix from mismatched evidence.

## Investigate and compare

Use `research` read-only for significant technical choices, unfamiliar
technologies and disputed claims. Frame the question and which result could
change the judgment. Check pinned versions, repository wrappers and existing
constraints. Verify material technical assumptions against applicable primary
sources. Cite decisive evidence with version and applicability. Reuse parent
research for the same question, versions and constraints. Keep routine local
facts local. Never send private code or data in a query, install integrations
or expand network access. In isolation use only trusted supplied evidence.
If the skill or evidence is unavailable, disclose that limit, use permitted
primary evidence directly where sufficient and leave unsupported claims open.

Compare the baseline, proposal and simplest viable alternative against the same
acceptance, safety, maintainability, compatibility, failure and cost criteria.
Respect mandatory constraints first. Prefer the author's solution on a tie.
State the decisive trade-off or why there is no viable alternative. Recommend
a separate design assessment for significant architectural decisions. Keep
security-specific work, cross-project repairs and publication with their owners.

## Trace and challenge

1. Start at the changed implementation and identify affected contracts. Trace
   upstream through unchanged callers, adapters, registration and entry points.
   Follow concrete inputs downstream through dependencies, storage, outputs
   and consumers. Check actual types, fields, return values and errors. Search
   other projects, generated clients and operational scripts where relevant.
   For each affected project state the contract, result and coverage gap.
   Give a separate integration result for each shared path.
2. Compare supported APIs, CLI output and exit codes, configuration defaults,
   serialized formats and persisted data. Exercise upgrades, mixed versions
   and rollback where supported. Distinguish an approved break from accidental
   loss. Identify the affected consumer and migration decision. Never infer
   permission to add an alias or shim.
3. At each side effect, consider interruption before and after it, including
   success with a lost acknowledgement. Trace retry identity, duplicate or
   concurrent delivery, persisted progress, restart, reconciliation, rollback
   and cleanup through the final user-visible state. Name any untested path.
4. Seek counterevidence for every material concern. Show a reachable trigger
   and violated expectation. Try guards, validation, intentional exceptions
   and alternate dispatch. Compare identical inputs on the base and candidate.
   Can a supported version, correct setup or existing test refute the claim?
   Check whether the remedy breaks another caller or invariant.
5. Prefer a focused reproduction with a discriminating control. A conclusive
   static trace can establish a defect when execution is unavailable. Cite
   the path and state what was untested. Static proof alone cannot authorize
   an edit. Compare base-pass/candidate-fail for a proposed regression and
   base-fail/candidate-pass for a claimed fix. Treat an existing failure as
   baseline unless the change demonstrably creates a new reachable failure
   or worsens its impact. Without a credible comparison, mark attribution
   unknown. Do not turn an unrelated baseline issue into a change request.
   Omit disproved allegations. Report unresolved hypotheses separately with
   the missing evidence, never as counted defects or invented blockers.

For performance claims require comparable measurements on identified versions.
Record workload, scale, environment, units, repetitions, variation and effect
against a baseline or budget. Quantified operation counts establish only those
counts. Never infer latency from complexity, an isolated timing or noisy runs.
Label unmeasured risks as hypotheses and propose the smallest useful benchmark.

## Severity Rubric

- P0 Critical: exploitable security issue, data loss, auth bypass, secret
  exposure, irreversible corruption, production outage risk, or a change that
  should not merge or ship.
- P1 High: likely bug, regression, race condition, unsafe migration, broken
  contract, missing critical test, major reliability issue, or security
  weakness that should be fixed before merge.
- P2 Medium: maintainability, test, error-handling, observability,
  performance, compatibility, or edge-case issue that materially increases
  future risk but may not block every merge.
- P3 Low: minor cleanup, naming, documentation, small refactor, non-blocking
  test improvement, or style issue backed by repository standards.
- Nit: optional polish that should never block unless the repository explicitly
  treats it as required.

P0 is the highest priority. Priority describes impact and urgency; it does not
authorize remediation. A P0 or P1 may be gated, while a bounded P2 may be safe
to fix.

## Remediation Eligibility

Classify remediation independently from priority.

Mark `Auto-fix: Safe` only when all of these are true:

- the finding is high-confidence and attributable to the active review scope
- intended behavior is clear from current repository evidence
- the fix is bounded, minimal, reversible, and preserves unrelated changes
- the fix does not cross a public, data, security, architecture, dependency, or
  external-state boundary
- a focused test or deterministic check can prove the remediation

Mark `Auto-fix: Gated` when any of these apply:

- behavior or business intent is ambiguous
- the finding is baseline, unknown-attribution, or out of scope
- the remedy changes architecture, ownership, or a broad implementation shape
- the remedy changes a public API, CLI, configuration, schema, serialization,
  data lifecycle, migration, compatibility, or dependency contract
- the remedy changes authentication, authorization, tenant isolation, crypto,
  secrets, other sensitive security boundaries, or external exposure
- the remedy performs destructive work, writes to external systems, changes
  deployment or production behavior, or requires a broad rewrite
- focused proof is unavailable or the change cannot be made without absorbing
  unrelated dirty work or targeting a different snapshot

Do not convert a gated finding into a safe fix because it is urgent. Record the
decision, owner, or additional evidence required to proceed.

## Focused Fix Validation

`code-review` owns proof of only the Safe findings it changes. Before changing
the implementation, declare a finding-specific regression test or deterministic
check and establish its negative control:

- run an existing proof and observe it fail for the finding's expected reason,
  or
- add only the focused regression test first, run it, and observe the expected
  failure before changing the implementation

An already-green, irrelevant, or differently failing check cannot prove the
finding. If a safe negative control cannot be established, do not edit the
implementation. Reclassify the remediation as `Auto-fix: Gated` and use `Not
reproduced` or `Deferred` with the missing evidence.

Bind the negative control and repaired run to the same test, relevant inputs
and environment. Identify the original candidate plus any test-only change,
then the minimal repair delta. A successful worktree repair does not change a
staged snapshot or earlier commit. Recheck the final combined state for
interactions between fixes.

After each attempted fix:

- rerun the same finding-specific proof and require the expected green result
- add or update the focused regression test when the repository has a suitable
  test surface
- mark the finding `Fixed` only when that proof passes

After all attempted fixes:

- run the narrowest repository-native test target that covers the changed
  behavior and direct consumers
- run configured syntax, lint, and type checks scoped to changed files when
  those checks are available
- check whitespace on the exact reviewed snapshot
- review only the code-review-touched diff for new regressions, unintended
  files, and unrelated dirty-worktree absorption
- prefer validator no-write and no-cache settings, then remove only exact
  task-created caches, reports, or generated artifacts and confirm none remain

Outside Git, compare the preserved original with the repaired files and run
scoped file checks for whitespace and syntax. Record any missing coverage.
Do not initialize a repository in the supplied directory.

Choose checks with documented exit semantics before execution. Plain
`git diff --check` covers unstaged tracked changes; `git diff --cached --check`
checks already staged changes within the review scope. Neither inspects
untracked files. Do not stage files to make a review check work. For new
files, prefer existing file linters. If a Git whitespace check is needed,
copy only the reviewed files into a separately owned disposable directory,
initialize Git there, use `git add --intent-to-add -- .` only in that copy,
then run `git diff --check -- .` there. Preserve the actual checkout and index,
and remove only the exact task-owned copy when finished.

Never combine `git diff --no-index` with `--check`, including comparisons
against `/dev/null`. The [Git diff documentation](https://git-scm.com/docs/git-diff)
states that `--no-index` implies `--exit-code`, which is incompatible with
`--check`; exit 1 can mean differences rather than a whitespace error. Do not
hide nonzero exits or retrospectively redefine an unexpected failure as an
expected result. Preserve the command, output and failure evidence, diagnose
the check, and follow the owning workflow's recovery rules before retrying.

Classify failures before changing disposition:

- If the focused proof still fails, or a broader check fails because of the
  attempted patch, restore only that attempted patch with a scoped inverse edit,
  never a destructive Git command. Mark the finding `Deferred`, retain the
  evidence, stop repairing that finding, and identify troubleshooting as the
  next responsible workflow.
- If the focused proof passes and a broader check exposes a causally independent
  baseline failure, retain the proven fix, report the separate blocker with
  accurate attribution, and do not absorb it into the current repair.
- If causality cannot be established, do not report the finding as `Fixed`.
  Use `Deferred`, `Needs decision`, or `Needs owner review` according to the
  missing evidence.

Focused validation is not complete project alignment. Any remedy requiring
coordinated public API, CLI, configuration, schema, CI/workflow, security,
generated-artifact, or documentation changes remains Gated and may recommend a
separate explicit alignment workflow.

## Finding Ledger And Disposition

Complete the initial ledger before remediation. Preserve every initial finding
through the final report, including later changes in confidence. Correct any
retracted claim explicitly and exclude it from confirmed counts. Give each
finding:

- a stable ID, title, P0/P1/P2/P3/Nit priority, confidence, and merge or release
  blocking status
- scope attribution: introduced, baseline, unknown, or out of scope
- location, expected and actual behavior, causal path, impact, supporting and
  contrary evidence, smallest remediation and material alternative considered
- version-linked observed validation, limitations and proposed proof test
- `Auto-fix: Safe` or `Auto-fix: Gated`, with a reason
- final disposition: `Fixed`, `Needs decision`, `Needs owner review`,
  `Deferred`, or `Not reproduced`

Group the final ledger by P0, P1, P2, P3, and Nit, omitting empty groups.
Within each group, list blockers first and then higher-confidence findings.

## Blocking Conditions

Request changes when any of these are present:

- Correctness: code likely fails the stated requirement, breaks an existing
  contract, mishandles a realistic edge case, or introduces inconsistent state.
- Security: code weakens authentication, authorization, input handling,
  secrets management, sensitive-data handling, tenant isolation, dependency
  safety, or secure defaults.
- Data safety: code can lose, corrupt, duplicate, expose, or irreversibly
  transform data without safeguards.
- Reliability: critical paths lack safe handling for retries, timeouts,
  partial failure, concurrency, cancellation, idempotency, or resource cleanup.
- Testing: behavior changes have no meaningful tests and cannot be justified
  as documentation-only, configuration-only, or truly mechanical refactoring.
- Operations: code can break deployment, rollback, migration order,
  observability, runtime configuration, or on-call diagnosis without a
  mitigation plan.
- Reviewability: the change is too large, mixed-purpose, generated without
  clear provenance, or impossible to understand safely from the available
  context.

## Correctness And Edge Cases

Check whether:

- expected behavior works for normal inputs and states
- empty, null, missing, malformed, duplicate, large, slow, stale, expired,
  unauthorized, and out-of-order cases are handled where relevant
- invalid state transitions are prevented and valid transitions are explicit
- errors are handled intentionally and do not leave partial state
- repeated requests, retries, or reruns do not create unintended duplicates or
  corruption
- callers and downstream consumers still receive valid behavior

## Tests And Verification

For a changed interface, exercise the actual caller and implementation together
on the reviewed version. Substitute only unrelated outer effects. Assert the
observable result and important failure behavior. Inspect what the tests
actually call and assert, including fixture shape, skips and mocks. A mocked
verifier can accept a raw client even when the real verifier needs a services
object. Show the check detects the bug using a known failing revision, an
existing negative case or an authorized isolated control. Never inject faults
into the reviewed checkout. If real interaction cannot run, identify the gap,
describe the needed integration test and limit the conclusion accordingly.

Check whether:

- tests cover the user-visible or contract-visible behavior changed by the code
- at least one test would fail for the bug or failure mode being fixed
- important boundary, negative, and error cases are covered
- integration boundaries with storage, external systems, serialization,
  configuration, or public interfaces are verified where relevant
- tests are deterministic, readable, isolated enough for their purpose, and not
  overly coupled to implementation details
- local verification matches repository CI expectations where possible

Treat coverage as a risk signal, not proof of correctness.

## Security And Privacy

Within an implementation review, identify security-adjacent risks in changed
code. For a dedicated security scan, threat model, or remediation workflow, use
`apply-security`.

Check whether:

- trust boundaries and untrusted inputs are identified
- validation and canonicalization happen at the correct boundary
- identity assumptions are explicit and enforced
- authorization checks cover resource, tenant, action, and caller context
- secrets are not logged, committed, exposed, passed through unsafe channels,
  or stored insecurely
- sensitive data exposure is minimized in collection, retention, access, logs,
  metrics, and errors
- user-controlled data is not interpreted as commands, queries, paths,
  templates, or code without safe binding or escaping
- new or changed dependencies are necessary, maintained, and not obviously
  unsafe from available repository evidence
- security-relevant actions leave useful, non-sensitive audit evidence

## Reliability And Operations

Check whether:

- external calls and long-running operations have bounded execution
- retries are bounded, use backoff where appropriate, and are safe for the
  operation
- the system can recover or degrade safely when one dependency fails
- shared state, ordering, locks, async execution, and race conditions are
  handled deliberately
- files, sockets, memory, handles, temporary resources, and background work are
  cleaned up
- load, queue growth, rate limits, and resource exhaustion are bounded
- logs, metrics, traces, audit events, health signals, and error messages make
  new failure modes diagnosable without exposing sensitive data
- rollback, reconciliation, repair, or runbook changes are clear where needed

## Design And Maintainability

Perform a deep code-quality audit of the changed implementation. Rethink how
to structure or implement the changes to meaningfully improve code quality
without changing behavior. Work to improve abstractions, modularity,
succinctness, and legibility.

Primary questions:

- Is there a code-judo move that would make this dramatically simpler?
- Can the change be reframed so fewer concepts, branches, helper layers, or
  modes are needed?
- Does this improve or worsen the local architecture?
- Did the diff add branching complexity where a better abstraction should
  exist?
- Did a previously cohesive module become more coupled, more stateful, or
  harder to scan?
- Is the logic living in the right file, package, and layer?
- Did this change enlarge a file or component past a healthy size boundary?
- Are repeated conditionals signaling a missing model, helper, policy,
  dispatcher, or state machine?
- Is the implementation direct and legible, or does it rely on special cases
  and incidental control flow?
- Is each abstraction earning its keep, or is it only a wrapper?
- Did the diff introduce casts, `any`, `unknown`, nullable modes, optional
  flags, or ad-hoc object shapes that obscure the real invariant?
- Is feature logic leaking through a shared path or API boundary?
- Is orchestration more sequential or less atomic than it needs to be?

## Findings To Escalate

Investigate these signals. Escalate only when the trace shows concrete risk
or a violated contract. Judge priority by impact. File size, indirection and
style alone do not establish a defect:

- A likely bug, broken contract, or realistic regression path.
- A missing critical test for behavior that changed.
- Security, data, reliability, or operations risk that can fail in production.
- A complicated implementation where a clearer reframing could delete whole
  categories of complexity.
- A refactor that moves code around without reducing the number of concepts a
  reader must hold in their head.
- A file crossing from below 1000 lines to above 1000 lines due to the change,
  especially when the new code could become a focused module or helper.
- New conditionals bolted onto unrelated code paths.
- One-off booleans, nullable modes, flags, or fallback branches that complicate
  existing control flow.
- Feature-specific logic leaking into general-purpose modules.
- Generic magic handling that hides simple data-shape assumptions.
- Thin wrappers or pass-through abstractions that add indirection without
  simplifying the caller.
- Unnecessary casts, optional parameters, `any`, `unknown`, or loosely shaped
  objects that muddy the contract.
- Copy-pasted logic where a helper or shared model would reduce complexity.
- Refactors that pass tests but make the code less modular or less readable.
- Temporary branches that are likely to become permanent debt.
- Bespoke helpers where the codebase already has a canonical utility.
- Logic added in the wrong layer, package, or service.
- Sequential async flow where independent work could run in parallel and make
  orchestration simpler.
- Partial-update logic that makes state harder to reason about than an atomic
  structure would.

## Preferred Remedies

Prefer remedies that reduce risk and remove conceptual load:

- Establish the failing proof first, then fix the smallest causal path and
  rerun that proof.
- Add a boundary, negative, or failure-path test when the implementation risk
  is real and the current suite would not fail.
- Move ownership so the feature becomes a natural extension of an existing
  abstraction.
- Reframe the state model so conditionals disappear.
- Turn special-case logic into a simpler default flow with fewer exceptions.
- Extract a helper or pure function when it removes duplication or isolates a
  stable concept.
- Split a large file into focused modules before it becomes hard to scan.
- Move feature-specific logic behind a dedicated abstraction.
- Replace condition chains with a typed model, explicit dispatcher, or policy
  object.
- Separate orchestration from business logic.
- Collapse duplicate branches into a single clearer flow.
- Delete wrappers that do not clarify the API.
- Reuse canonical helpers instead of near-duplicates.
- Make type boundaries explicit so control flow becomes simpler.
- Move logic to the package or layer that already owns the concept.
- Parallelize independent work when doing so also simplifies orchestration.
- Restructure related updates into a more atomic flow when partial state would
  be brittle.

## Approval Bar

Apply the bar below to demonstrated risks. An optional simplification cannot
block approval. Missing critical evidence calls for a qualified decision or
a context blocker, without inventing a code defect.

- no likely bug, regression, broken contract, unsafe data path, or critical
  missing test
- no visible security-adjacent or reliability issue that needs owner review or
  remediation before merge
- no clear structural regression
- no obvious missed opportunity for dramatic simplification when a plausible
  path is visible
- no unjustified file-size explosion
- no spaghetti growth from special-case branching
- no hacky or magical abstraction that makes the code harder to reason about
- no wrapper, cast, or optionality churn obscuring the real design
- no architecture-boundary leak or avoidable canonical-helper duplication
- no missed decomposition that would materially improve maintainability

Use these review decisions for the inspected scope. Report any failed
mandatory check separately from defect attribution. A local decision never
grants permission to publish or merge.

- Approve: no blocking finding found in the reviewed scope.
- Request changes: one or more P0/P1 blockers, critical missing tests, or
  structural blockers should be fixed before merge or release.
- Needs owner review: the risk crosses a security, data, operations, product,
  or domain boundary that cannot be judged from code evidence alone.
- Blocked by missing context: the review cannot be completed safely without a
  required diff, base, docs, tests, CI signal, or owner input.

## Review Tone

Be specific, neutral, actionable, proportional, transparent, and concise.
Reserve blocking language for real merge or release risks.

Useful phrasing:

- This can fail when `<scenario>` because `<evidence>`. Add `<minimal fix>` and
  prove it with `<test>`.
- This change has no test that would fail for `<failure mode>`. That makes the
  regression risk hard to accept.
- This duplicates the retry policy in two callers. Can both use the existing
  policy so they keep the same timeout?
- This adds another special-case branch into an already busy flow. Can we move
  this behind its own abstraction?
- This works, but it makes the surrounding code more tangled. Keep the behavior
  and restructure the implementation.
- This looks like feature logic leaking into a shared path. Can we isolate it?
- This abstraction seems unnecessary. Can we keep the direct flow?
- Why does this need a cast or optional here? Can we make the boundary explicit
  instead?
- This looks like a bespoke helper for something the codebase already owns.
  Can we reuse the canonical helper?
- There is a code-judo move here: reframe the model so these branches
  disappear.
- This refactor moves complexity around, but it does not delete it. Can the
  model become simpler?

## Output Priority

Prioritize findings in this order:

1. Exploitable security issues, data loss, production outage risk, or
   irreversible corruption.
2. Likely bugs, regressions, broken contracts, and unsafe state transitions.
3. Critical missing tests for changed behavior or realistic failure modes.
4. Reliability, concurrency, operations, deployment, rollback, and
   observability risks.
5. Structural code-quality regressions and missed dramatic simplifications.
6. Spaghetti or branching-complexity increases.
7. Boundary, abstraction, ownership, and type-contract problems.
8. File-size and decomposition concerns.
9. Legibility and maintainability concerns.

Prefer a smaller number of high-conviction comments over a long list of
cosmetic notes.

## Evidence behind the checks

- [Git comparisons](https://git-scm.com/docs/git-diff),
  [index entries](https://git-scm.com/docs/git-ls-files),
  [index export](https://git-scm.com/docs/git-checkout-index) and
  [checkout conversions](https://git-scm.com/docs/gitattributes) explain why
  snapshots can differ.
- [Google review guidance](https://google.github.io/eng-practices/review/reviewer/looking-for.html)
  covers context and test sensitivity. Its [review standard](https://google.github.io/eng-practices/review/reviewer/standard.html)
  explains how to choose between sound designs.
- [Python mock guidance](https://docs.python.org/3.12/library/unittest.mock.html#autospeccing)
  illustrates why isolated tests can miss interface errors.
- [API compatibility](https://google.aip.dev/180),
  [safe retries](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)
  and [benchmark stability](https://pyperf.readthedocs.io/en/latest/run_benchmark.html)
  illustrate the checks. The project's accepted contract determines applicability.
