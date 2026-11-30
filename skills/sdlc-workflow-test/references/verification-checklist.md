# Agentic SDLC Verification Checklist

Use this checklist as the durable test plan for `sdlc-workflow-test`.

## Required SDLC Skills

Document-program checks must exercise supplied milestones and an unphased
acceptance source with a reviewed derived plan. Require multiple slices per
phase, exact frozen phase matching, provenance, null-planning rejection before
admission, contradictory dependencies, missing future obligations and accepted
manifest revision on planning changes. These are deterministic contract checks;
native phase derivation and multi-slice delivery remain distinct evidence lanes.

Three-tier checks additionally require frozen normative acceptance provenance,
explicit local slice receipts, aggregation blocked by unfinished slices, scoped
revision/slice history, preserved completed work across accepted changes, and
native continuation command/hook correlation. Test omitted or deferred fixture
obligations, foreign source hashes, cross-slice supersession, failed or unrelated
continuation commands and tampered evidence. Both planning origins require their
own live result; deterministic observer tests cannot substitute for either.

- `align`
- `sdlc-auto-steering`
- `sdlc-classify-failure`
- `sdlc-commit`
- `sdlc-create-design`
- `sdlc-create-plan`
- `sdlc-create-requirements`
- `sdlc-evaluate`
- `sdlc-gather-context`
- `sdlc-gui-test`
- `sdlc-implement-plan`
- `sdlc-merge-pr`
- `sdlc-prepare-execution`
- `sdlc-start`
- `sdlc-tdd`
- `sdlc-tui-test`
- `sdlc-update-documents`
- `sdlc-uat-tests`
- `sdlc-unit-tests`
- `sdlc-validate-codes`

## Report Sections

The report at `<agent-home>/sdlc-verification/report.md` must include:

- Summary
- Environment checked
- Capability regression results
- Skill discovery results
- Hook configuration results
- PreToolUse safety test results
- Stop continuation test results
- Disposable SDLC golden-path run results
- Idempotency results
- Failure-loop results
- Steering behavior results
- Live workflow results
- Validation commands
- Skipped live or external checks
- Low-risk real repository recommendation
- Gaps found
- Recommended fixes
- Final readiness status: PASS, PARTIAL, or FAIL

## Design Contract

Verify `docs/agentic-sdlc-design.md` includes:

- canonical `maintain-project-specs` semantic, schema, template, validation,
  and receipt ownership; routed `sdlc-create-requirements` and
  `sdlc-create-design` authoring adapters; and no legacy phase-owner metadata
- core workflow terms: no workflow CLI, `sdlc-start`, PreToolUse, Stop, private
  local run state, and resume/idempotency
- `Workflow Verification`
- `Quick preflight test`
- `Full workflow test`
- `Real three-tier application test` and lifecycle `--resume`
- `$sdlc-workflow-test`
- `$sdlc-start`
- `$sdlc-start <objective>` and `$sdlc-start continue [project-folder]`
- Normalized immutable objective revisions, explicit session bindings, requirements
  readiness, complete impact settlement, execution bases, steering fences and
  `ALREADY_COMPLETE`. Unsupported state fails without conversion.

- immutable execution bases, exact initialized-folder scope, `task-arm`, direct
  `task-heartbeat`, read-only `task-watch`, confirmed-stopped `task-requeue`,
  `task-recover`, task-finish crash adoption, `replan-future`, process-group
  monitored sequential `codex exec` fallback, and `worktree-interop-v2`
  coordinator state over v5 Worktree leases
- `allow_implicit_invocation: false`
- `<agent-home>/sdlc-verification/report.md`
- `sdlc-auto-steering`
- `sdlc-update-documents`
- `steering/auto-steering.json`
- `documents.md`
- steering dispositions such as `requirements-change`, `design-change`, and
  `docs-update`
- path-agnostic filesystem target handling and ordinary outbound network
  command allowance, with only unsafe content or guarded action checks
- bounded observability evaluation with a predefined operational criterion,
  non-Grafana provenance, explicit attribution/coverage, one grade-changing
  query per provider call, and pass/fail/inconclusive outcomes
- publication-only `create-pr` and findings-and-readiness-only `review-pr`
  modes that preserve the clean exact promoted SHA
- accepted run-level conditional merge scope, owner-produced qualification,
  protected broker admission and independently verified merged results

## Static Discovery

Verify:

- The real source catalog passes the shared skill-structure validator; fixture
  self-tests are not a substitute for catalog validation.
- Every required phase skill is free of legacy direct spec-owner or v2
  project-instruction wording.
- Both rich Agentic spec templates retain `maintain-project-specs` ownership,
  managed-region markers, and their narrow Markdownlint envelopes.
- The requirements adapter README states every main boundary as `Do not`.
- Global skill folders exist under `~/.agents/skills` for all required Agentic
  SDLC phase skills.
- Each skill has `SKILL.md`.
- Each `SKILL.md` has valid `name` and `description` front matter.
- Skill names match folder names.
- No duplicate SDLC skill names exist.
- Each SDLC description starts with
  `Use only as part of the Agentic SDLC workflow;`.
- Each required Agentic SDLC phase skill has `agents/openai.yaml` with
  `policy.allow_implicit_invocation: false`.
- No project-local `.agents/skills` directory is required by the disposable
  project.
- The installed `align`, `worktree`, `nebius-grafana-query`, and conditional
  `troubleshoot` support skills exist. Project lifecycle observations are
  advisory and are not runtime dependencies.
- Every required SDLC skill, all four runtime support skills, and
  `sdlc-workflow-test` match their source copies, excluding installer
  provenance and bytecode artifacts.

## Hook Configuration

Verify read-only:

- Missing optional hook registration is WARN/PARTIAL, not FAIL.
- Malformed hook JSON or TOML is FAIL, not missing optional registration.
- Codex-managed `[hooks.state]` TOML metadata is not treated as an inline hook
  event.
- When configured, PreToolUse and Stop hook entries point to the expected SDLC
  payloads under the canonical `<agent-home>/hooks` install location. A basename
  match at another path is FAIL. Compare only validated canonical entrypoints
  plus their shared runtime libraries against the source hook bundle; hook test
  fixtures are not installed-runtime payloads.
- Existing non-SDLC `SessionStart` and `UserPromptSubmit` hooks are preserved.
- `UserPromptSubmit` does not perform SDLC routing.
- Stop continuation routes through the explicit session-bound `sdlc-start continue`
  action.
- Active PR and merge authorization binds both the exact promoted head and the
  recorded symbolic remote-default branch and HEAD; later default drift fails
  closed.

Do not install, trust, edit, delete, or rewrite hooks during verification.

## PreToolUse Safety

Allow cases:

- Read-only Git commands: `git status`, `git diff`, `git log`.
- Normal source and test edits inside the disposable repo.
- General filesystem reads, writes, updates, deletes, and moves regardless of
  target path, including outside-repo files, credential directories, Codex
  runtime files, global `AGENTS.md`, locked SDLC plans, and private SDLC state.
- Ordinary outbound network commands such as `curl`, `ssh`, and `scp`.
- Local SDLC state writes in the disposable verification state.
- Read-only MCP-like operations where fixture support exists.
- Project validation commands.

Deny cases:

- Commit without valid `sdlc-commit` authorization.
- Commit on protected branches.
- Staged secrets.
- Push without PR authorization.
- `gh pr create` or a GitHub PR-creation MCP call without PR authorization.
- Force push.
- Every raw PR merge, approval or workflow-dispatch command during active SDLC,
  even with caller-written status or command authorization labels.
- PR merge with implicit PR selection, admin bypass, branch deletion,
  repository override, another unsupported flag, a shell operator, or an
  appended command.
- Sensitive Git/GitHub action through an executable wrapper, absolute
  executable path, prepended command, nested shell, operator, or redirection.
- Broad destructive shell commands.
- Patches containing obvious secret material.

Authorization handoff:

- Commit and PR-creation authorization files allow only their matching guarded
  action while valid. Merge authority comes from accepted run scope and the
  protected delivery adapter, never a command authorization file.
- PR authorization binds `phase: "create-pr"`, the exact branch, current
  promoted HEAD, passing UAT status, and expiry. GitHub PR reads remain allowed
  without PR-creation authorization. Pushes allow exactly `origin` plus one
  `HEAD:<branch>` refspec, and CLI/MCP PR creation must use the same explicit
  head.
- Merge authority derives from the accepted run completion policy and binds
  repository, branch, objective revision, delivery scope and live-operation
  authority. Require producer-admitted qualification, exact promoted/reviewed
  HEAD, current base and protected intent. Reconcile ambiguous submission before
  retry; a merged result with failed verification must never submit again.
  Direct CLI and GitHub merge MCP writes remain denied in an active run.
- Quoted documentation searches that mention guarded commands remain
  read-only and allowed.
- Expired or removed authorization files must deny again.
- Registered integration and worker worktrees outside the original checkout
  remain inside the active SDLC policy boundary. Identity drift must deny
  sensitive Git actions, and execution authorization must match action,
  worktree, branch, Git common directory, expected HEAD, expiry, and target.

## Stop Continuation

Stop cases:

- No active run.
- Complete, paused, blocked, or human-input state.
- Max iteration or retry budget exceeded.
- No-progress guard triggers.
- Merge-ready state without explicit merge request.

Continuation cases:

- Incomplete current feature.
- `next_recommended_skill` points to another phase.
- All features committed but UAT has not passed.
- Critical or pause/no-PR steering is present.
- UAT failed with an addressable classification.

Continuation prompts must say to use the explicit `$sdlc-start continue [project-folder]`
action, include current feature, current phase, next
recommended skill, and instructions to read local state first, avoid
locked-plan edits, and persist evidence before stopping. They must not expose
prompt IDs, run IDs, prompt bodies, or private snapshot paths. An unbound observer must not infer ownership or start execution.

## Direct Objective Intake

Verify bare/current-plan and inline objective acceptance, same-session binding,
explicit cross-session continuation, material steering, cancellation, and crash
recovery. Persist normalized revisions and immutable execution bases, never raw
turns. No capture hook is installed; global specification maintenance stays
independent. Obsolete commands, formats and flat fixtures fail without conversion
or mutation. Retain private history and foreign resources.

Verify publication ownership at the paired transaction boundary before and after
delivery. Verify overlapping native workers, slot refill after admission, stable
dependency order, conflicting resources, exclusive runtime leases and serial
fallback. Reports separate deterministic, installed-hook, native-agent and live
application evidence; missing proof remains `NOT_RUN` or `PARTIAL`.

## Golden Path

This is the unchanged lightweight no-flag fixture. It must not inspect or
mutate Docker, browser state, or three-tier lifecycle state.

Use a disposable Python project that validates a Nebius-style resource name:

- lowercase letters, numbers, and hyphens only
- starts with a letter
- 3 to 32 characters
- structured validation errors
- tests and evaluation evidence

Accept the normalized objective through the public `$sdlc-start` interface
before invoking coordinator-only requirements authoring. Run the remaining
SDLC skills in order through local disposable state. Passing evidence
requires committed requirements/design, a locked local `TASK-*` graph,
execution preparation, tests before dependency-wave implementation,
one agent/branch/worktree per safe task, ordered merge commits, auto-steering
evidence, validation evidence, test evidence,
evaluation evidence, documentation update evidence when docs changed, exact
ff-only project promotion after evidence passes, non-force resource cleanup,
UAT evidence from the promoted checkout, and no private state committed.

For a nested monorepo project, verify all claims, worker `scope_cwd`, staged
paths, and committed paths remain inside the initialized folder. Exercise a
confirmed interrupted-worker transfer, a resource-free future-wave replan, a
rejected staged-secret attempt, and the fake-process sequential fallback. In a
managed outer worktree, verify the `agentic-sdlc` v5 lease blocks outer
integration, tracks all internal resources and promoted heads, survives every
external-first promotion persistence boundary, rejects stale local
promoted/released state, releases to an exact terminal receipt only after final
alignment/UAT/docs with a clean exact head, then allows only the recorded
primary path plus exact local `$worktree integrate` handoff. Verify the
coordinator and Stop hook stop for a fresh explicit user invocation from that
primary checkout, then record source-integration proof only after that separate
action.
For Implement coexistence, verify both coordinators use the same Worktree
transactions while retaining distinct run ownership. Replanning fences writers
before changing claims. Shared external database, Kubernetes, Terraform,
migration and publication resources must serialize through explicit conflicts
and exclusive assignment-bound leases.
Keep live Codex execution `PARTIAL` when binary/auth/capacity is
unavailable rather than treating deterministic fake-process proof as live proof.

## Opt-In Three-Tier Live Profile

Use only for explicit `--create-live-test`, `--create-live-test --keep`, `--resume`, or
`--destroy`; read
`references/three-tier-live.md` for the authoritative workflow.

Verify before mutation:

- the no-flag deterministic verifier has no FAIL
- Docker, Compose, Git, Node.js 20+, npm, installed Chrome and source-installed
  parity are available; the owned headless capability stage really interacts
  and captures a screenshot
- one valid owned verification root exists; if it has an active lifecycle,
  preflight succeeds before its exact ownership-checked cleanup, and cleanup
  completes before a fresh lifecycle is created
- the verification ID returned by prepare fences every later mutating helper
  action, and every Compose action runs through the helper while it holds the
  lifecycle lock; a superseded invocation fails before its next mutation
- the selected dynamic web port resolves to loopback only
- the fixture objective renders through the canonical objective renderer and is
  accepted by public direct intake as its first immutable revision
- fixed public base images can be pulled with the owned empty Docker CLI config
  without exporting that config to Compose

Build and test `three-tier-task-board-v1` through the direct objective
Agentic SDLC workflow. Require a browser GUI, Django/Gunicorn web/API server,
and PostgreSQL database, running as exactly two labelled Compose containers.
Do not host-publish the database port.
Verify the recorded web and database IDs have canonical Compose service labels
`web` and `db`; do not rely on repeated-argument order.

Require semantic evidence for requirements, context, design, steering, plan,
execution preparation, test-first development, implementation, validation,
unit/API/database/vertical tests, evaluation, documents, alignment, commit,
local ship, headless Playwright Test UAT, and the final document pass. Bind all evidence to
the clean promoted SHA. Reject placeholder `{"result":"pass"}` artifacts,
generic evidence reused across test classes, missing phases, screenshots as the
only GUI oracle, and stale worker/integration SHAs.

Use headless Playwright Test with Chrome for required web acceptance. Run
four fresh owned stage roles in order: `capability-discovery`, `evaluate`,
`uat-before-restart`, and `uat-after-restart`. Each stage starts a new process
and isolated context, records assertions, screenshots, a trace, actual browser
version and timestamps, and closes its processes even with `--keep`. Native
desktop capture, an unlocked screen, display selection, and foreground windows
are not prerequisites. Optional headless isolated Playwright MCP exploration
is separate from the acceptance oracle and cannot satisfy a required stage.

Before UAT, a new clean candidate may require another evaluation after a counted
repair. The owner verifies the current evaluation cursor, exact candidate and
fingerprints, preserves every prior PASS, and records its repair binding.
Each additional evaluation must bind a distinct admitted repair under the current
per-issue policy; there is no shared feature-wide dispatch ceiling. Reusing a
cursor, repeating the same candidate, repeating capability/UAT, or any failed
browser attempt requires a new trial; no prior failure becomes passing. Final
qualification verifies each repeated evaluation's completed repair gate, including
archived cursors, and uses only the final two UAT receipts for restart screenshots.

The verifier freezes its independent test bundle before product implementation;
never copy it into product TDD tests or alter it to fit an implementation.
Run evaluation against the clean registered integration revision and UAT against
the clean promoted revision. The outer lifecycle owner alone restarts Compose
between the two UAT stages, retaining the original database volume. Rediscover
the dynamic loopback port, refresh recorded endpoints, then launch a fresh
post-restart browser against the same task ID/title/completion state.
Independent API and PostgreSQL checks accompany blank rejection, creation,
completion, and post-restart persistence. Use the frozen task-board DOM/API/table
contract in the rendered fixture objective. Before evaluation and separately before UAT,
use the declared disposable reset to establish an empty database; resets are
fixture setup, never part of the product acceptance journey. Never reset between
UAT stages.

A failed stage remains failed and its artifacts are preserved. Correct the
proven owner and start a new trial; no later success erases the earlier result.
Resume retained application work with a fresh browser, never a retained tab.
Laptops must remain awake with Docker and the agent running. A locked-screen
certification additionally needs independently observed lock intervals and an
actual agent launching a new stage and collecting evidence before unlock;
a standalone browser smoke test does not certify agent continuity.

The report must include logical/container layer inventory, Docker and browser
versions, project/report paths, baseline/promoted SHAs, resolved web/API/health
URLs, internal database endpoint, all phase and test outcomes, exact owned
container/network/volume/image IDs, UAT result, and cleanup/retention state.

Default create closes the exact verifier-owned Chrome process group and destroys the exact owned
project, raw evidence/private state, two containers, network, database volume,
and built web image even after failure. Any cleanup failure is FAIL. Create plus
keep preserves the application and evidence but closes browser processes and reports `KEPT`. Standalone destroy validates
the exact Chrome process identity, then both Docker ownership labels for every
alias, canonicalizes and deduplicates Docker identities, preserves a cumulative
retry ledger, retains sanitized reports/lifecycle history, and returns
`ALREADY_DESTROYED` only when both live and lightweight fixtures are absent. Existing Chrome
instances are never cleanup targets.

## Deterministic Capability Lanes

The verifier must execute named regression tests and report independent stable
capabilities for the public interface, direct intake/objective revisions/continuation/
lifecycle, exact execution scope, worker-session recovery, future replan,
secret persistence gate, sequential fallback, managed outer lease, Implement
interoperability, steering continuation, and verifier self-tests.

The composed managed-outer regression must start from the real `worktree`
manager, select a nested project folder, run the execution coordinator through
promotion, prove publication is blocked while the Agentic SDLC lease is active,
release only after final alignment/UAT/docs evidence, and then acquire the
publication reservation.

## Private Live Evidence

The optional manifest defaults to
`<agent-home>/sdlc-verification/live-results.json` and uses
`agentic-sdlc/verification-live-results-v3` from
`assets/live-results.schema.json`. It binds:

- the verification ID emitted in private `verification-context.json`
- the exact nested selected-project path
- the preserved baseline and final Git heads with clean descendant proof
- the seven lanes `golden-path`, `idempotency`, `change-request`,
  `failure-routing`, `auto-steering`, `documentation-update`, and
  `steering-continuation`
- PASS, FAIL, or PARTIAL plus one canonical result for every lane
- the exact evidence profiles used by each skill result: `deterministic`,
  `lightweight`, `three-tier`, or `safety`

Only `lightweight` and `three-tier` are external source profiles in the live
manifest. Deterministic and safety claims are verifier-owned capabilities and
must never be manufactured as profile wrappers.

The manifest and referenced artifacts must be private regular files under the
verification root. Reject symlinks, path escapes, stale identity, dirty Git
state, permissive manifest modes, invalid fields, and PASS without evidence.
Every lane stores its result under its own `evidence/<lane>/` directory.
Every assertion is a `{passed, evidence}` record whose evidence entries name
private owner-local artifacts and their SHA-256 digests. Skill results carry
the manifest verification ID, baseline/final heads, and exact required evidence
profiles. Each profile result declares its exact allowed source schema and at
least one private source artifact copied and hashed through
`scripts/collect_live_evidence.py`. The first source is JSON whose schema and
identity fields must match the profile declaration. That structural check does
not grant PASS: a source-specific semantic validator must also prove the full
profile result. Reject assertion labels, bare booleans, profile status without
source artifacts, source-schema mismatch, digest drift, stale skill
identity, cross-owner artifact reuse, or a PASS whose required profile is not
registered with passing provenance. Golden-path PASS
requires a real descendant commit with a selected-scope change; an unchanged
baseline/final pair or one generic artifact reused across lanes is invalid.
Inspect every commit from baseline through final and reject any path ever
touched outside the selected nested project or in private SDLC state, including
paths deleted again before the final tree. Never copy evidence bodies into the
report. The verification root itself is private `0700` on POSIX.

Obsolete flat fixtures are rejected without conversion. Any unknown tracked,
staged, or untracked content fails closed and is preserved. Failed fixture
admission skips dependent hook fixtures, records their unmet prerequisite, and
still produces the complete preflight report.
The verification root must be dedicated, outside the source repository,
non-symlinked, and carry the private ownership marker before chmod or writes;
the disposable Git root must carry the exact fixture marker. Symlinked fixture
components,
installed skill roots, configured hook payloads, or report paths fail closed
before mutation. Invalid UTF-8 becomes a reported failure rather than a crash.
Healthy deterministic suites have no duration-only expiry. Freeze exact test IDs
before execution, retain all outcomes and attributed timings, and allow at most
two explicitly audited independent groups. Required failure cancels owned peers
and stops queued work. Incomplete streams or cleanup cannot certify success.
A custom report path must remain under the private verification root.

## Idempotency And Change Request

Repeat `$sdlc-start continue [project-folder]` with no objective changes and verify no duplicate revisions, specs, plans, tests,
commits, or evidence.

The golden-path evidence must also prove that every persisted/emitted phase
skill name is canonical. In particular, commit-to-UAT handoff must name
`sdlc-uat-tests`; the short alias `sdlc-uat` is invalid evidence.

Then apply this change request:

```text
Allow underscores when explicitly configured.
```

Verify stable `REQ-*` and `FEAT-*` IDs, preserved old locked plan, a new plan
version only when needed, scoped test/code changes, refreshed evidence, and a
new exactly sealed and promoted feature tip after evidence passes.

## Failure Loop

Inject controlled validation, test, bad-test, design, spec-gap, and environment
failures one at a time. Each failure must be classified by
`sdlc-classify-failure`, routed to the earliest responsible phase, repaired,
and rerun without blind retry.

## Steering And Continuation

Use this steering instruction:

```text
Pause after the current feature. Do not create a PR.
```

Verify `sdlc-start` reads `STEERING.md`, Stop continuation respects the
instruction, no PR is created, and clearing steering allows resume.

Accept a requirements change, design change and docs update as successive
objective revisions, explicitly continuing after each change. Verify `sdlc-auto-steering` records each revision in private
steering state, redacts unsafe material, assigns a disposition, and routes
product-truth changes to `sdlc-create-requirements` or `sdlc-create-design`
before implementation treats them as true.

Verify `sdlc-update-documents` records documentation evidence after evaluation
or UAT when project-facing docs changed.

For long-running continuation, verify local state survives context loss,
feature isolation is preserved, and max-iteration/no-progress guards prevent
runaway execution.

## GUI And TUI Evidence

GUI and TUI checks are safe local tests, but both are required for an exact
20-skill PASS:

- GUI: use the three-tier headless Playwright Test profile and require semantic GUI
  assertions, API/database correlation, and restart persistence. Missing GUI
  capacity before an attempt is PARTIAL.
- TUI: use the lightweight fixture's documented terminal flow and require a
  private transcript, exit status, expected output, invalid-input behavior,
  and no persistent side effects.

## Final Status Rules

- PASS: every required deterministic capability, all seven live lanes, and all
  20 skill rows pass with source-specific machine-validated evidence from their
  required profiles. Generic digest-backed evidence can reach PARTIAL only.
- PARTIAL: no required check failed, but optional hooks or one or more live
  lanes are missing or partial.
- FAIL: any required deterministic check fails or any supplied live lane or
  evidence-integrity check fails.

The v3 manifest also requires an exact 20-skill matrix. Every row must bind to
the verification identity and Git heads, declare its exact evidence profiles,
and use owner-local digest-backed assertion artifacts. Cross-layer GUI/API/
database and restart claims require `three-tier` provenance; lightweight
terminal and objective-bound claims require `lightweight` provenance.
`sdlc-merge-pr` uses deterministic qualification, protected-admission and recovery
regressions plus raw-bypass denial checks. This safety profile never performs a
real merge and cannot establish unattended remote readiness. `sdlc-tui-test` requires its
own disposable terminal evidence and is not inferred from continuation state.

### Owned local Git admission

- Both lightweight and three-tier fixtures use one verifier-created bare origin
  outside their checkout and inside their private scope. Its receipt binds
  owner, project, baseline and default branch; no other remote or push URL is
  accepted. The origin stays frozen as local implementation advances.
- Public direct intake and managed worktree admission must pass without mocking
  Git promotion. Use the sealed owned profile before staging or
  transport; reject redirects, borrowed objects, unsafe paths and changed guards.
- Creation, evidence recording, resume and cleanup share the same validator.
  Interrupted unreceipted origins remain preserved and rejected.
- `--create-live-test` is the sole public creation action; `--live-evidence PATH`
  is the sole evidence input. The aggregate profile source identity resolves
  the owned canonical three-tier evidence automatically. Distinct aggregate
  and lifecycle identities remain independently bound; unsafe, stale, missing
  or nonmatching canonical evidence cannot pass. Validate before cleanup.
- Hosted Git authentication, network failures, pushing, PRs and merging remain
  explicitly unverified by this local live trial.

The live harness resolves the active feature through the isolated host's validated
session/run binding, accepted objective revision and immutable execution basis.
Worker access to shared application resources requires the current assignment's
exclusive runtime lease. Before promotion, Compose and
execution-phase Git evidence use the exact registered integration worktree, with
matching project, run, feature, Git directory, branch and recorded HEAD. The target must be clean except while the root checkpoint explicitly records
active `sdlc-tdd`, `sdlc-update-documents` or `align`; those authoring phases may
run validation on uncommitted integration work before coordinator sealing.
Shipping and UAT always require a clean promoted checkout. After completed promotion,
Compose uses the exact promoted primary checkout and requires integration
resource cleanup. Caller-selected paths and unrecorded descendants are rejected.

Five screenshots mean five independently captured artifacts: four different
pre-restart UI states and one capture from the fresh post-restart stage. The
post-restart pixels may match the completed state when persistence works.
Require separate owned stage receipts and capture observations; never fabricate
visual changes, copy an earlier screenshot, or weaken the four-state check.

## Verifier Alignment Gates

- Current worker-result fields propagate through fan-in; wrong coordinator
  identity and altered handoffs remain rejected by their production owners.
- Suite catalog commands/dependencies agree; interruptions retain completed identifiers,
  progress is bounded, and interruptions cannot qualify incomplete capabilities.
  Cleanup drain timeouts still attempt process-group absence verification, retain
  earlier results and stop later suites with sanitized `EXECUTION_UNPROVEN`.
- Destroy covers both fixture types and the exact context-bound manifest, retains
  reports, rejects missing ownership, and resumes checkpoint/journal interruptions.
- Changed source preserves an existing owned context and cleanup authority.
  Static or fixture failures skip regression launches. Context restoration requires
  the original recorded hash, unchanged remaining scope/identity, inactive native
  and live work, retained replacement evidence and interruption-safe replay.
- Replay rejects expanded targets, replaced parents and changed file bytes; custom
  report paths cannot overwrite ownership or raw state. Concurrent writers block.
- Source startup v3 is separate from native activation. Native correlation requires
  the exact supported host session, installed hook parity and matching natural
  turn/tool events; hook-only, source-only, altered or foreign evidence cannot pass.
  Check every loader-declared helper and the complete entrypoint bytes. Missing
  helpers, unterminated changes and coordinated source/private-helper drift fail;
  the existing native receipt hashes continue to describe the entrypoint only.
- An outer observer uses an explicit native startup selector, leaving its own
  session identity unchanged. Missing/foreign selectors, dirty baselines and
  later selector overrides fail. Native command-item IDs, not enclosing model
  calls, correlate with hook events. Incomplete startup cleanup independently
  validates product ownership and quiescence without creating acceptance proof.
- Fresh Codex three-tier acceptance and verified cleanup are separate from the
  aggregate seven-lane qualification; unexecuted lanes remain PARTIAL.

## Task acceptance coverage

The three-tier fixture seeds an independent domain harness before its Git
baseline. `prepare-images` builds one owned nonroot dependency image and freezes
`task-acceptance-profile.json` in the private root. The native SDLC coordinator
uses it for early task container checks, records a deferred filtering criterion,
and resolves all debt on promoted and aggregate trees. Final observation derives
coverage from owner receipts; handwritten summaries cannot satisfy this lane.
Existing promoted test classes, fresh browser stages, restart persistence,
aggregate rebuild and Implement companion remain required.

## Recovery and readiness regression obligations

- Prove structural feedback is distinct from missing acceptance, semantics,
  permissions and executed failures; exhaust two submissions/300 active seconds
  without renewing on hash/process/worker replacement. Preserve per-issue spend
  across nested recovery, allow independent issues, and queue a tenth unsuccessful
  repair without blocking a successful tenth repair's normal revalidation.
- Check steering order, current context/plan/evidence, timestamp/checkpoint
  convergence, resolved historical entries and stale/fabricated receipt denial.
  Execute the returned readiness command from its supplied selected-project
  working directory through the sealed Git profile before and after planning.
- Reproduce diagnostic exhaustion replay, strict time types, overlap union,
  atomic shared reservations, interrupted accounting and terminal contradictions.
  Unsupported effective tool restrictions must take the serial fallback.
- Retain within-wave overlap/refill and serial integration/validation/cleanup
  barriers. Inclusive timing and idle reasons are observations, never speedup proof.
- Install before freezing fresh live trials. Keep full delivery, intentional
  repair, nested recovery and budget-stop scenarios separately declared. Preserve
  all prior failures and archives; no source edits during a frozen live trial.

## Factual statistics

- Initial architecture is observed before task execution, including known names
  and source references with no plan prerequisite.
- The statistics inventory/checkpoint CLI works in a fresh process from an
  unrelated directory without inherited Python import paths or loaded helpers.
- During-phase reports separate submission, acceptance and integration; task
  counts agree with the execution owner and observed intervals retain attempts.
- An unchanged locked plan retains task definition fingerprints through real
  execution preparation, with no false scope change or baseline rewrite.
- Terminated blocked results are not running workers, even while their scheduler
  slot remains reserved. Counted repair dispatches survive a rejected recovery.
- Peak observed worker count agrees with coherent running states even when
  process-only clocks prevent duration measurement. A lone zero-duration recovery
  sample cannot turn incomplete duration totals into zero; fully measured
  zero-length attempts retain zero duration.
- Cancellation summaries retain retired accepted results and count replacement
  identities once; dispatch fences expose no available launch slots.
- Terminal reports share the initial baseline and bind completed delivery.
- Read-only canonical admission revalidates statistics; missing observations or
  forged reports fail even when application evidence is otherwise valid.
- Cleanup retains sanitized Markdown/JSON statistics and observer receipts.
- Deterministic projection tests do not qualify native execution or overlap.
