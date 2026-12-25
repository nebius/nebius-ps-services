# Changelog

All notable changes to the reusable Agent Skills are tracked here.

## [Unreleased]

- Build the document renderer with the upstream Pillow ImageMath fix and
  document the native build prerequisites.
- Read Dockerfile FROM instructions without regular expression backtracking.
  Keep image checks and final-stage user checks across line continuations.

- Implement reconciles whole-design or explicitly bounded coverage, including
  unplanned features and individual acceptance checks. It imports design-only
  projects through the specification owner and preserves lightweight maintenance.
  The Codex Stop review and final local release validate candidate-bound
  acceptance. Installed parity covers the design, specification and release owners.
- Reconcile stale features, requirements without a ready design, and features
  whose mapped requirements have all been superseded before acceptance.
  Design reviews recognize migrated record IDs. Soft-wrapping a criterion
  bullet preserves its semantic fingerprint.
- Recheck the live integration ref and newly added in-project design sources
  at completion. Dispatch reserves capacity for work with ready criteria.
  Preserve selection through requirement retirement and recover a relocated
  delivery checkout after branch drift. Worktree deletion recovers interrupted
  cleanup of branch settings.

- After the lead refreshes the roster and capacity, Implement's Stop hook
  directs it to assess the current cycle. A verified wait for an external
  prerequisite identifies an unfinished criterion, its owner and revisit event.

- Clarify Implement hook denials for a source read or transaction the hook
  cannot classify, a missing session selector, and an invalid queue status
  query. Document how to distinguish a rejected call from a paused queue.

- Review nested design sources on every Implement start and continuation.
  The lead maps requirements to verifiable criteria, accepts plans and
  dispatches ready tasks under the existing worker limits. Codex checks the
  full reviewed criterion set at voluntary Stop and requests the next local
  action when work remains. A preliminary empty review can enroll the first
  criteria on resume. Changed producer criteria hold affected consumers,
  including those using archived results. A binding peer Stop fences the
  observed generation during ordinary queue writes.

- Preserve evidence of the original stopped heartbeat when relocating an
  unsealed queue. Its owner can also recover that evidence for an existing
  move and complete a fresh roster check and handoff from the sibling.

- Extend Implement checkout relocation to manually paused tasks. Keep isolated
  registrations, conflict stages, pending queue work and immutable archive
  history in place. The previous checkout stops accepting queue operations.

- Add `$skills:implement --restore-delivery-branch <preservation-checkout>`
  for a checkpointed owner whose original checkout is on the wrong feature
  branch. Verify pending edits and staging in the sibling before restoring
  the recorded branch. Recovery keeps the task paused for separate delivery.

- Add `$skills:implement --relocate-delivery <new-checkout>` to transfer a
  verified paused milestone while preserving its task, queue and history.

- Add `$skills:worktree --delete` for independent task worktrees after a
  verified GitHub merge. Cleanup preserves unknown files and worktree-specific
  Git settings and refs. It removes the unchanged local branch and reports
  a copyable Codex `/cd` to the primary root on success and replay. Task
  creation and cleanup both show where the default branch is checked out.

- Move Implement's on-demand eight-field development report to `progress-report`.
  Use `status` for the delivery destination, permission, blockers and PR handoff.
  When requested at startup, final delivery to the feature worktree follows full
  acceptance. Use `--deliver` for a resumable intermediate milestone. Delivery
  status distinguishes the invocation worktree from the recorded destination
  and checks the full repository for changes that would enter the PR.

- Hold Implement dispatch when a bound worker disappears before its first roster
  observation. Keep its reservation charged until its state is resolved.

- Fast-forward the clean default checkout after an ordinary PR merge, including
  a separate linked worktree. Run `$skills:update-branch` from that checkout
  for an on-demand refresh. Both workflows preserve local-ahead or divergent history.

- Create independent task worktrees by default with `$create-branch`. Use
  `--no-worktree` for an in-place switch. Update and publish from the selected
  task checkout and resume existing Implement sessions at their recorded destinations.
  Automatic branch names use the enclosing project folder, with the origin
  repository name as the fallback. Isolated creation preserves the caller’s `FETCH_HEAD` and verifies the fetched
  commit against the advertised default before creating the branch. The branch
  update workflow checks the same identity before merging the remote default.

- Bound plugin coordinator output while the process is running. Include all
  Implement test modules in workflow CI.

- Allow literal worktree listings among other local reads, and recognize
  bounded Implement source searches with repeated quoted patterns and multiple
  explicit files. Heartbeat origin errors identify the enclosing Git worktree
  root needed to run the helper.

- Fix three false denials in the Worktree hook. A literal
  `git branch --show-current` can run among other reads. A bounded `rg -n`
  search of Implement source can include action names or accompany a read
  of the local workflow documentation. Git mutations, transaction calls,
  dynamic write paths and inline Git still receive their existing checks.

- Route bare and explicit local `--pause-mcp` through approved application
  coordinators. Allow graceful shutdown of the verified idle server after
  refresh and report migration, worker recovery and activation separately.
  Preserve native delivery and pause results on late coordinator failure.
  Exit nonzero and defer reload guidance when recovery is required.
  After a busy refusal, report the restored setting and identify what to
  check before retrying.

- Lead Implement progress reports with coding tasks started and results
  accepted since the last report. Keep queue depth for requested diagnostics
  and retain the ten-task preparation target for dispatch decisions.

- Include the current GitHub repository in performance feedback by default.
  Explicit repository and source selections take precedence. Search Jira by
  the selected person's activity and recorded roles. Count each ticket once
  using their latest verified involvement within the report period.

- Fix false home-directory errors in the shared Worktree PreToolUse guard
  when a quoted checkpoint note contains a time estimate. Check overwrite
  and append destinations, including symlinks, and identify the guard as
  Worktree in failure messages.

- Support an explicit application coordinator during a single approved
  local Codex install. Recheck source and trust around worker drain and
  verify delivery before completing activation and restoring the server.

- Reject surrounding whitespace in performance report identifiers, site
  origins, timestamps and links before counting work. Continue to normalize
  spacing in display names, titles and summaries.

- Add one statistics box to performance feedback reports with selected
  merges by repository and role, qualifying Jira tickets and original
  Confluence pages. Use the verified first name in summaries and show each
  linked PR's **Author** or **Contributor** role above its outcome.

- Start each performance feedback section with boxed executive summaries.
  Highlight GitHub work by project, summarize Jira problems together and
  describe Confluence page topics together. List important PRs once across
  repositories by descending merge time, with dates and links. Use consistent
  headings, regular body text and thin rules in the default report layout.

- Add opt-in `--cover-page` and default `--no-cover-page` to all six
  create-document styles. Count covers in exact totals and start visible
  numbering at 1 afterward. Keep coverless deck titles visible on slide one
  and ignore host cover suggestions when checking the page budget.

- Make local plugin installation skip and report remote entries. Compare
  approved Codex MCP builds and tool definitions in the calling session,
  request one shared refresh for confirmed differences and report whether
  a new session is needed. Unchanged packages get the same check. The
  five-second recheck includes all servers and still runs if the refresh
  reply is lost, without sending another refresh. Conflicting workflow
  versions block refresh and restart advice.

- Resolve the signed-in accounts for personal `create-document` performance
  reports without an account prompt. Check each source against its reader
  and hold delivery when identity cannot be verified.

- Add `create-document --style performance-feedback-report` with `--since`,
  `--user`, `--repo` and `--sources`. Default to a concise linked Word report
  in `~/Documents/` covering three calendar months. Check all requested
  sources and their site addresses, reject conflicting ticket or PR identities
  and handle nonbreaking spaces in display text. Hold delivery until coverage,
  accuracy, language and layout reviews pass. Reuse dated Jira involvement
  through a private handoff while preserving standalone Jira reports.

- Recover interrupted draft reviews without rearming dispatch. Keep timer
  notices informational during delivery and allow retirement of stale
  proposals. Verify the sealed review at release, publish archives atomically
  and bound restoration across all draft origins.

- Bound cumulative milestone journals separately at 2 MiB so large reviewed
  path inventories can be delivered and recovered without widening ordinary
  transaction limits.

- Prepare reviewed draft plans during Implement delivery. Preserve conflicting
  variants privately, verify restoration before cleanup and check the same
  contents before release and continuation. Defer coding until resume.

- Verify older macOS worktree registrations against every original grant
  during local milestone delivery. Pin the observed directory identity for
  cleanup and reject changes after that point.

- Verify a previously reconciled destination for the first Implement
  milestone using the closed scoped merge, both histories and the recorded
  branch. Pin that evidence through delivery and reject a later substitution.

- Add explicit Implement `--deliver` and `--deliver --takeover` for local
  feature-branch milestones. Verify combined work before delivery and track
  cleanup separately. A verified release lets one session continue with a
  fresh baseline while retaining unfinished work, queue history and budgets.
  Block final closure while queue work or planner decisions remain. Recheck
  the Git index before resuming so hidden edits cannot consume a release.
  Recheck worktrees on retry and verify each cleanup target after recording
  intent. Keep evidence for accepted changes already on the human branch.

- Refresh Codex plugin discovery before explicit hook approval and verify
  saved content and loaded declarations after reinstall. Report pending hook
  review and protect MCP pause recovery during removal and shutdown. Reject
  invalid installer selections and distinguish unchanged local updates.

- Allow routine dependency downloads during implementation, continuation
  and takeover. Preserve explicit network limits and distinguish offline
  test execution from acquiring verified inputs.

- Make blocker diagnosis, design, prerequisite repair, isolated testing and
  verification part of ordinary Implement work and continuation. Preserve
  genuine approval requirements and retry limits.

- Add Implement's optional `--test-in-container` for fresh or resumed work.
  Reuse verified baselines and per-platform builds for isolated installation,
  startup and source checks. Keep the tested inputs and results across handoffs.

- Separate shutdown instructions, continuing restrictions and missing evidence
  in Implement handoffs. Recheck earlier limits on continuation and takeover
  so an authorized local test can proceed in a fresh isolated environment.

- Release paused Implement tasks on explicit continuation. Recheck remaining
  holds against current evidence, preserve dependencies and attempt limits,
  and require fresh worker and capacity observations before dispatch.

- Update `code-review` to establish intent, identify each tested version and
  trace real interactions across projects. Challenge findings against the
  baseline and evidence, including compatibility, recovery and performance.
  Add workflow diagrams, twelve quality cases, Git controls and offline scoring.
  Verify supplied files outside Git. Require a retained change to an authorized
  file for repair credit and count unexpected outputs as scope violations.

- Add `install-plugins --pause-mcp` for busy local Codex application upgrades.
  Keep the app-server running, retry the application's own safety checks and
  restore the previous MCP setting after verified success or a safe refusal.
  Report unfinished recovery separately from package installation.

- Support Implement takeover in a fresh session after an in-place macOS
  restart and forward commits on the human branch. Verify directory continuity,
  checkpoint history and each owner transfer. Preserve worktree reservations,
  finite allowances and staged edits.

- Give the Codex primary a fixed, current-user PID lookup for Implement
  heartbeat consumers during plugin installation. Direct blocked inline process
  searches to that query. Preserve execution, identity and workflow checks.

- Add an offline evidence comparator and optional serial outcome recorder to
  `optimize-pytest`. Check per-test outcomes, shard membership and coverage
  before judging timing changes. Account for repeated work, stale inputs and
  concurrent workers without adding a required plugin or development step.
  Reject inherited pytest arguments before collection and conflicting JSON
  fields before combining evidence.

- Embed test-driven development and impact analysis in Implement. Preserve
  regression proof through worker handoffs and checkpoints, apply coverage
  floors to comparable measurements and coordinate broader tests at acceptance.
  Keep suite optimization optional and project-specific checks intact.
- Prevent a competing Implement observer that missed the queue lock from
  taking the state lock and suppressing a coordination notice.
- Include heartbeat state in Implement source comparisons and check section
  links in the testing instructions. Keep protected storage and cross-skill
  tests in their respective suites so standalone checks run with only their
  declared files.

- Add bounded immutable history to Implement's existing queue owner. Preserve
  exact receipts, task attempts, planning debt, dependency credit and takeover
  roots while reclaiming current metadata. Require quiescence, digest-bound
  membership, raw-predecessor comparison and atomic head publication. Keep all
  existing caps and budgets; failed reclamation returns `archive_no_reclaim`.
  Bound index insertion as well as lookup and reject nonadvancing or misplaced
  child prefixes before using historical membership.

- Extend Implement's existing retirement owner to superseded planning proposals
  and never-started planning tasks. Require actual delivery and reject/correct
  decisions for assigned proposals; refuse undecided submissions. Preserve
  history, budgets and carried actions without dependency or product credit.
  Replace impossible unassigned-planner submission advice with retirement review.

- Coordinate application-owned state upgrades for approved local Codex plugins
  with exact checkout trust and a matching declaration. Check before replacement,
  recheck the verified package even on unchanged installs and local updates,
  and report blocked or incomplete work without exposing child output.
  Reject duplicate fields in approvals, declarations and replies. Defer host
  reload advice while application compatibility is unresolved.

- Report missing or pre-opening Implement cycle reconciliation as the fixed
  prepublication `cycle_reconciliation_missing` rejection. Preserve actual
  observation freshness, queue/request bytes and receipt history; unknown or
  postpublication errors remain unconfirmed and require reconciliation.

- Report an occupied Implement planning area as the fixed prepublication
  `planning_area_assigned` rejection. Preserve the existing assignment and
  require its returned plan to be reconciled before another planner uses that
  area; unknown and postpublication failures still require reconciliation.

- Preserve validated Python-literal provenance in the local shell guard so
  Markdown quote checks and literal punctuation cannot become shell redirections
  or separators. Keep real shell-tail destinations, inline writes, publication,
  secrets and native authority checks enforced.

- Require an exact planner assignment before Implement can claim or project a
  planning task for dispatch. Align live orchestration fixtures with that order
  while preserving pinned historical state, coding/review admission and limits.

- Report oversized Implement action lists as a fixed prepublication rejection,
  preserving uncertain-write reporting for later or unknown failures. Document
  both 128-entry limits and evidence-based obligation consolidation without
  dropping unfinished work, resetting history or changing dispatch authority.

- Increase Implement's bounded decoded-history capacity to 32 MiB so retained
  cycle ledgers have room beyond the former 16 MiB ceiling. Preserve the physical,
  task and receipt caps, cleanup reserves, complete history and expansion checks.

- Bound Implement orchestration CLI acknowledgments without repeating complete
  action and completion-unit ledgers. Preserve canonical receipt payloads, claim
  tokens and dispatch decisions, and nonauthorizing exact replay.

- Release queue and heartbeat state locks while deriving coordination advice.
  Recheck the captured queue and active reporting state before deduplicated
  publication, preserving concurrent dispatch, stop and reporting boundaries.

- Review PR intent, design alternatives and caller regressions consistently
  across native agents and isolated runners. Separate advisory feedback,
  verified summaries and passing evidence. Distinguish blocked reasons and
  keep strict report-only requests free of publication effects.

- Keep lead-owned planning blockers visible as preparation opportunities when
  admitted planner capacity is spare. Advise distinct publication, input-closure
  or acceptance preparation while preserving holds, external owners, pending
  results, capacity limits and the lead's final decisions.

- Require planner submission before new result acceptance. Keep missing
  submissions from assigned planners visible and retain their planning areas;
  preserve historical unassigned work without inventing delivery debt. Allow the canonical
  submission operation to deliver an already accepted result with matching
  settled evidence, preserving history and separate promotion/dispatch checks.

- Correct native Python Add-file secret-screening false positives for exact PEM
  delimiter literals and chained cleanup targets ending in None. Preserve
  key-material, ambiguous-context, adjacent-match and other-tool protections.

- Apply one literal-free AST check to credential-expression exemptions, including
  tuple assignments and nested calls, subscripts and attributes. Keep runtime
  generation and bound references available while rejecting nested text, bytes
  and formatted or template literals.

- Require evidence-based descriptions in `create-pr`. Explain the problem,
  outcome and validation for each affected project. Preserve author text,
  refresh verified generated prose after repairs and check the published
  title and body. Preserve edits inside issue sections and require verified
  removal of stale closing lines before repair pushes. Include a reusable
  skill template and worked examples.

- Recognize multiline Python runtime credential expressions in complete native
  Add-file patches without exempting literal values or other tool origins.
  Screen raw and bytes literal prefixes and align the existing Git-inspection
  diagnostic test with its executable-discovery guidance.

- Keep blocked planning areas, queued coding holds and retired prerequisites
  visible in bounded Implement coordination notices. Retire obsolete queued
  coding/review tasks with zero attempts and honest null output, preserving
  ownership, history and dependency refusal. Route closed planner packets through
  existing atomic contract promotion and prepare execution lanes at dispatch.

- Explain unsupported heartbeat source readers with fixed system inspection
  commands. Describe conservative inline Git lookup refusals as ambiguity, and
  admit the direct read-only `git --exec-path` query without path assignments or
  appended subcommands. Preserve mutation, caller and shell-composition guards.

- Compress large Implement queue snapshots with a bounded lossless storage
  frame when smaller. Preserve every logical receipt, task and attempt; retain
  physical/logical limits and cleanup reserves. Keep status/replay nonmutating
  and reject malformed, recursive, trailing or excessive compressed data.

- Let Implement queue mutations wait within one shared second for transient
  generation/queue lock contention. Preserve nonblocking observers, immediate
  native invalidation and all publication/admission checks.

- Release the Implement queue writer lock before deriving advisory summaries.
  Keep protected snapshot reads and mutation admission unchanged; add a
  deterministic observer/writer interleaving regression and held-lock control.

- Report queue validation and lock refusals only when they occur before
  publication. Add fixed reasons for invalid bounded lists, unsupported
  dependency-shortfall claims and busy queue locks; preserve uncertainty for
  unknown, revoked and postpublication failures, even with matching error text.

- Classify the exact native Codex worktree-creation tool as bounded local
  isolation preparation for the current primary, with an explicit existing
  commit and closed arguments. Preserve external-mutation, caller identity,
  retained-workflow and subsequent ownership/write boundaries.

- Reduce Implement coordination overhead: omit redundant queue-transaction
  advisories, expose bounded actionable task IDs, reuse per-snapshot storage
  accounting, and report known prepublication refusals explicitly. Preserve
  periodic reporting, lifecycle revocation, admission and uncertain-effect recovery.
- Admit closed system SHA256 source inspection through the heartbeat guard and
  explain separate data preparation for ambiguous inline code. Keep composed
  heartbeat execution prohibited; prioritize publishing returned plans before
  increasing planning concurrency.

- Add concise installer completion summaries on stderr while preserving stdout
  JSON and exit codes. Separate package installation/update/inspection from
  unverified runtime activation and incomplete hook setup. Application owners
  handle schema checks and migration.
  Identify host-managed builtins explicitly during inspection.

- Store repeated Implement cycle rows once through bounded same-file backward
  references. Preserve complete logical receipts, results and attempt history,
  retain the 4-MiB file limit and enforce a separate 16-MiB decoded-state bound.
  Keep status/replay nonmutating and apply cleanup/claim reserves to both limits.

- Clarify protected Implement heartbeat output handling: capture the execution
  tool result without shell redirection, and reconcile retained receipts before
  retries. Make the hook diagnostic actionable while preserving all admission
  checks; cover direct queue calls and rejected shell composition.

- Require evidence of affected consumers before deferring plugin installation.
  Compare actual replacement/reload effects with pinned source and private
  environments; preserve native migration quiescence and report precise unknowns.
  Add independent-refresh regression and behavioral evaluation cases.

- Add an explicit terminal disposition for obsolete settled Implement coding
  and review proposals. Preserve their specifications, original results,
  attempts, receipts and budgets without fabricated redispatch or acceptance.
  Keep dependencies blocked, require current ownership and observations, and
  retain planning's existing decision workflow.

- Preserve an immutable stale ordinary contribution with a normal-hook
  preparatory commit, then integrate its exact history through a distinct finite
  allocation at the current accepted base. Keep original ownership/remainder
  guards and final combined qualification; add no production owner transition.
  Cover hook failure, drift refusal, exact parents, prerequisite preservation and
  terminal replay with real-Git regression checks.

- Surface Implement coordination debt on active tool events between periodic
  reports: stale observations, unprocessed results, useful idle planning capacity
  and dispatchable work. Deduplicate bounded notices without another timer,
  automatic dispatch or tool blocking. Prioritize plan decisions and contract
  publication, and check actual role capabilities before reusing worker handles.
  Keep planning/refill, implementation dispatch/results and reporting as three
  independently triggered responsibilities of one coordinator; bounded turns
  prevent historical review debt from starving independent work.
  Require post-dispatch quiescence for returned-work notices, matching canonical
  settlement so a reused handle's earlier idle state cannot look like completion.

- Require Implement to fill useful available planning slots or retain specific
  uncovered-area blockers when the coding buffer is short. One active planner
  no longer hides other eligible areas and idle capacity at cycle closure.
  Preserve native/resource/storage/serial limits, failed cycles and all history;
  hooks remind the lead and never launch agents themselves.

- Clarify Implement takeover from a stopped read-only source: distinguish a
  permitted receiver-bound release message from source checkpoint/queue writes
  and the receiver's canonical ownership transfer. Reuse current durable sealed
  evidence without redundant writes; preserve actual mode restrictions,
  quiescence, current-owner checks and all failed evidence.

- Add receipt-bound Implement planning assignments, one-to-three-contract
  proposals, explicit lead decisions and accountable coordination cycles.
  Preserve historical queues and attempts; refill across accepted backlog areas
  and favor needed planning in newly available capacity. Heartbeat acknowledgment
  now requires a completed cycle tied to its token, queue revisions, native
  bindings, report and carried action obligations. Track stable acceptance-unit
  states/deltas separately from task throughput.
- Set the managed Codex spawned-thread default/check to 30, excluding the lead;
  Implement retains four planning and sixteen implementation workers plus lead
  and obeys lower observed native capacity. Align project-spec hook observation
  with the canonical 2 MiB limit and distinguish read failures. Admit bounded
  absolute system inspection commands without weakening execution or scope
  guards. Preserve all eighteen hook registrations.

- Recognize literal prefix/suffix search data in inline Python, including a
  tuple of Markdown fence markers inside a function or loop. Preserve screening
  of every resolvable path and refusal of actual unresolved path targets;
  unsupported search argument shapes remain guarded.

- Handle unresolved home-like string-count patterns as data for simple literal
  string receivers. Markdown fence checks no longer fail as unresolved homes;
  every resolvable path stays screened regardless of receiver inference, and
  unknown receivers and actual unresolved shell/path operands remain guarded.

- Size Implement's retained queue for sustained work: 1,024 task references,
  8,192 receipts and 4 MiB, preserving all history and existing cleanup reserves.
  Account for claim growth in both atomic admission and the shared launch batch;
  keep ready coding visible under storage pressure. Expose storage usage and
  fixed pre-publication refusal reasons without weakening uncertainty handling,
  native worker limits, resource policy or attempt budgets.

- Split Implement's managed capacity into four planning workers and sixteen
  implementation workers, including reviewers, plus one lead. Require fresh
  observed native capacity and open-handle usage; honor a lower native ceiling
  and reserve exact handles before reactivation. Derive one compatible batch
  across both pools, preserve unresolved history and exact read-only receipt
  replay, and distinguish active versus charged counts in the existing eight
  report fields. Keep the ten-ready-coding buffer, serial exclusion, resource
  controls and shared thirty-minute heartbeat unchanged. Static/source evidence
  does not establish native activation or twenty-one-agent execution.

- Separate Implement's planned coding backlog, ten-task ready buffer and
  currently dispatchable batch. Count prepared serial work honestly, declare
  whole-pool serial execution with a reserved conflict claim, and show bounded
  per-task modes and blockers. Require concrete backlog refill or unblocking
  work at coordination points. Add the queue row to eight-field reports and
  shorten the issue labels to Current issues and Parked issues; preserve
  dependency acceptance, worker limits, attempt history and the shared timer.

- Add a lightweight Python ready queue to Implement's existing combined Codex
  progress/dispatch heartbeat. Target ten prepared queued coding tasks and
  cap managed reservations at eight using fresh complete lead-observed rosters,
  including reviewers and uncertain starts. Preserve dependency, conflict,
  generation, quiescence and cumulative-attempt checks; report real shortages
  without a service, new agent framework or global native-enforcement claim.
- Allow independent coding preparation across accepted slices on frozen inputs
  while keeping integration, acceptance and promotion serial. Retain stale-base
  reconciliation, exact cleanup and sealed queue adoption after verified normal
  takeover; preserve unresolved attempts across interruptions. Keep one shared
  thirty-minute review interval and the eight-field progress report.

- Clarify continuation when a recorded Implement history merge freezes its file
  manifest before a necessary acceptance repair is found. Preserve the exact
  remainder, complete the preparatory merge through the existing owner, then
  allocate the repair within the same open logical slice. Keep final validation,
  acceptance, promotion and cleanup separate from intermediate commit state.
  Add a real-Git regression covering normal hooks, preservation, distinct child
  reservations and child-before-parent closure; no owner guard or command changes.

- Combine Implement progress reporting and dispatch review in one native Codex
  heartbeat, changing its default from ten to thirty minutes. An explicit custom
  interval controls both obligations. Reuse one current review token and the
  eight-field report; preserve ordinary dispatch, milestone reports,
  lifecycle invalidation and no-idle-wakeup boundaries. Add focused default,
  combined-prompt and lifecycle regression coverage to skills CI.

- Keep greater-than comparisons, right shifts and return annotations in quoted
  Python input from becoming false shell write targets. Preserve decoded literal
  arguments, real shell redirections, worker write limits and publication guards.

- Preserve destination files outside the selected project during Implement
  history reconciliation. Compute the three-way result privately, retain exact
  parents and conflict stages, and fence interrupted application before review
  and acceptance. Keep finite scope, concurrent-change and publication guards.
  Load the private merge module relative to its owner so existing absolute-path
  consumers remain independent of ambient module search paths.

- Allow read-only `git --version` inspection in retained local hook contexts,
  preserving mutation, publication and write-scope checks for subsequent commands.

- Fence Implement heartbeat start/stop transitions against an old-generation
  stop revoking a newer start, while preserving immediate native invalidation.
  Align launcher takeover guidance and avoid duplicate continuation rearming.

- Keep Implement continuation within the current native session. Add explicit
  `--continue --takeover` to discover another session automatically and arrange
  a verified cooperative handoff. Preserve task scope, budgets and ownership;
  add bounded current-owner discovery without a new registry or scheduler.

- Report Implement progress using the accepted plan's named completion units,
  separating complete, partial, blocked, not-started and unassessed work. Show
  known unfinished work, the current delivery stage and its next unmet condition,
  plus active implementers and review helpers. Keep historical counts and runtime
  qualification separate; percentages require a current, fully assessed finite
  scope and do not estimate effort. Preserve the existing cadence and add no
  tracker, runtime, acceptance rule or execution gate.

- Include the private heartbeat reference in the ordinary Implement verifier's
  declared source closure so isolated checks inspect all required documents.

- Align commit contract checks with project-scoped Implement isolation and make
  hook classifier fixtures independent of CI interpreter ownership and modes.
  Keep unsafe interpreter rejection covered without weakening runtime guards.

- Run the native hook consent, RPC and socket regression suites in skills CI.

- Fix selected hook approval remaining stale in running Codex sessions: use the
  native daemon's local control connection and request configuration reload on
  every explicit trust opt-in, including unchanged packages. Keep native hashes,
  version checks and policy controls; distinguish saved approval, requested reload
  and observed execution. Fail closed when the current task's daemon is unavailable.

- Add explicit `install-plugins --trust-and-enable-hooks` for selected installed
  hooks on install/update, including unchanged packages. Codex uses native hook
  identities, hashes and version-checked configuration writes; preserve unrelated
  hooks, managed policy and global disabling. Keep successful installation when
  activation is incomplete, return nonzero, bind continuation to reviewed contents,
  and report Claude effective-policy verification as unavailable.

- Reuse Implement start/continue authority and standing approval to review,
  trust and enable the required heartbeat through supported native controls,
  without repeated operator confirmations or routine status-check handoffs.
  Preserve exact-definition review and host safeguards; unavailable controls
  leave ordinary dispatch reviews available and do not prove activation.

- Describe conservative inline Git denials as ambiguous references, including
  Python metadata-field literals, without asserting an actual Git invocation.
  Preserve the original tokenizer and execution guards; document direct literal
  inspection for unsupported projections and cover implicit Python method calls.

- Distinguish unsupported Implement transaction and heartbeat command syntax from
  non-primary identity in checkpoint-related hook denials, preserving the
  existing grammar and guards.

- Default bare `install-plugins` skill/helper invocation to local installation
  from the caller's Git repository. Preserve explicit actions, remote selection,
  side-effect-free help and explicit force prerequisites.
- Prevent missing-host plugin preparation from omitting Codex overlay components
  or changing the effective skill selection through Claude's default discovery.
  Require an explicit host mapping when existing behavior cannot be preserved.
- Repository-wide skill alignment prepares Codex/Claude plugin metadata with
  repeatable, preimage-checked writes and preserves existing package boundaries.
  Nonstandard layouts receive relocation proposals before restructuring.
- Synthetic LinkedIn-layout and packaging regression coverage, including
  discovery aliases, concurrent changes, rollback and unchanged repeat runs.

- Local plugin installation distinguishes validated repository discovery aliases
  from required resources and verifies source integrity separately from native
  payload parity. Migration fingerprints remain strict.
- Installation guidance separates globally installed skill invocation from
  catalog-specific source bootstrap commands and explicit force shutdown.

- Add explicit `install-plugins --local --agent codex --force` for external-terminal
  shutdown plus installation. Preflight ownership and recovery before stopping
  the native daemon; signal only captured current-user Codex hosts and proven
  child jobs with identity rechecks and bounded TERM/KILL waits. Preserve normal
  quiescence, report partial shutdown and refuse self-termination or respawn
  chasing. Document the exact source command and cover shutdown with fixtures.

- Fix false migration blockers when an auxiliary executable lives below a path
  containing spaces, such as `Codex Framework`. Inspect executable names and
  copied-runtime arguments separately, retaining real host blockers and failing
  closed on unusable observations. Document managed daemon shutdown/restart.

- Document exact native bootstrap commands for local and published remote
  sources, both hosts, copied-installation migration, and skills-only npx usage.
  Preserve the caller repository when invoking an installed `install-plugins`
  helper. Add bounded PID/reason diagnostics and a safely quoted checkout
  continuation to quiescence refusals, preserving selected homes and migration
  checks. Cover self-snapshot execution and both host handoffs in regressions.

- Fix six `install-plugins` review findings: detect copied/native conflicts on
  unchanged remote installs; prevent rollback from overwriting concurrent files;
  honor Codex's Claude-format fallback and portable manifest precedence; inspect
  host-specific component defaults and merged declarations; and isolate malformed
  local-source failures within remote batches. Add focused regression coverage.

- Preserve Codex hook enablement/trust metadata during plugin migration;
  `[hooks.state]` no longer falsely triggers the inline-registration refusal.
- Scope native plugin inventory to the selected marketplace, avoiding unrelated
  Codex global-catalog fetches during local installation, updates, removal and
  recovery. Run local migration preflight first for actionable refusal messages.

- Validate Codex local plugin updates before replacing a working installation,
  and verify source stability and installed payload parity. Align the Codex
  configuration checker with both authenticated versioned and `local` cache
  layouts; ambiguous roots require review.

- Make the Nebius Platform Services native plugin the canonical distribution
  route for all 61 skills and reviewed hooks. Add `install-plugins` with local
  all-plugin installation, explicit remote selection, update/check/remove,
  recoverable ownership-aware copy migration, and separate trust/auth/reload
  reporting. Retire the Bash copy installer without a compatibility wrapper.
- Package the pending Codex Implement heartbeat with native async/streaming and
  lifecycle timeouts. Bind protected workflow owners to authenticated native
  plugin installations; preserve private state and unrelated registrations.
  Update setup checks, repair fixtures, documentation and CI for native packages.

- Limit ordinary Implement isolation to its selected project, frozen from the
  explicit target folder or invocation directory. Make authorized changes to
  sibling projects, skills and shared files directly in the current human
  checkout. Preserve concurrent edits, branch and staging; reconcile older
  outside-project worktree deltas promptly and exclude them from later slice
  commits and final delivery. Keep existing authority and explicit limits.

- Strengthen `diskspace-freeup` with typed credential/XDG and agent-container
  protections, protected-alias refusal, protection-bound snapshots and a read-only
  native cache-path preflight. Preserve automatic exact completed-artifact cleanup
  without routine questions. Add selective pip guidance, explicit broad-purge and
  browser/system boundaries, and disposable safety/evaluation coverage. Clarify
  authoring versus cleanup invocation and cover review-only and tool-free help.

- Disk cleanup reports show complete folder paths beside sizes and dispositions,
  define home-relative notation, identify grouped measurement scopes, and keep
  native managed-object IDs separate from host storage. Add synthetic report
  evaluations and correct the existing evaluation fixture reference.

- Distinguish exact primary-owned source cleanup from heartbeat execution while
  preserving installed-runtime, state, worker and downstream path restrictions.
  Keep the commit-owner task active through promotion and retirement so cleanup
  repairs can use a distinct contained allowance; close the parent last.

- Add a Codex native progress and dispatch heartbeat for explicit Implement start/continue:
  thirty minutes by default, with an optional natural-language integer interval of
  1–60 minutes. Prompt only the lead at active safe boundaries; require current
  epoch/generation/token checks and an actual dispatch review before acknowledgment.
  Disarm on pause, cancellation, checkpoint, completion and native interruption;
  preserve ownership through compaction. Use the eight-field progress report;
  preserve public commands and existing authority. No idle wakeup or
  Claude heartbeat support; native delivery qualification remains separate.
  Include the canonical context-state helper in shared runtime installation and
  reject conflicting copies before effects, keeping clean scoped installs complete
  without registering unrelated context hooks.
  Permit bounded literal source inspection without treating it as heartbeat
  execution; preserve worker, wrapper and reviewer-path restrictions.

- Accept empty byte literals as inert data in supported quoted Python heredocs
  after AST/token validation. Keep nonempty, combined and dynamic literals
  unsupported and preserve secret, command, native-owner and write-scope checks.

- Prefix Implement progress reports with the current laptop/workstation date,
  local time, time zone and UTC offset. Measure at reporting time, label unavailable
  clock data honestly and never substitute a remote clock as the laptop clock.
  Preserve the seven concise fields, half-hour and milestone cadence, and tool-free help.

- Add finite continuation allocations beneath active Implement tasks. Bind
  genuine current intent, exact parent ownership, contained scope and distinct
  accepted plans without reopening closed grants or reusing consumed slices.
  Preserve ordinary commit hooks, one-commit consumption and interrupted-effect
  reconciliation across new receipts and sessions; keep this a private owner
  operation. Never reconstruct a missing owner after allocation publication.

- Reuse standing user permission for same-repository skill fixes and behavior
  changes, including scoped local acceptance commits and reinstallation, without
  repeated approval requests. Keep repository edits isolated, finite commit
  ownership intact, and explicit limits and external actions separately scoped.

- Distinguish literal checkpoint prose from Implement transaction execution in
  both shared hook guards. Bind the narrow quoted-heredoc exception to the
  existing session-derived task-state file, retain secret and destination
  checks, and preserve indirect-call and native transaction restrictions.

- Add explicit-only `diskspace-freeup` for macOS and Linux: ranked disk review,
  scoped cleanup of proven disposable storage, current-project/MCP protection,
  preserved task summaries, and exact approval for unique inactive history.
  Include guarded filesystem helpers, safety fixtures and both-host metadata.

- Restore the explicit full-objective continuation gate: passing a slice's tests
  or saving a checkpoint does not end an accepted task. Carry only explicit
  limits, bind cleanup guidance into installed parity, and validate the current
  commit dependency in disposable installer fixtures.

- Implement keeps a clean owned baseline between slices, resumes pending
  integration/promotion/cleanup, and retires verified task-owned lanes before
  opening the next slice. Recovery preserves unrelated projects and staging.
- The existing commit owner supports finite native Implement slice allowances,
  exact scoped normal-hook commits and history-preserving candidate merges,
  with unrelated source/index preservation and interrupted-attempt recovery.

- Add Implement --checkpoint and --continue with durable private cross-session
  handoffs, observed host/session IDs, explicit quiescence and evidence recovery.
  Keep help/status read-only and preserve uncommitted isolated work and budgets.

- Use seven concise Implement progress fields for accepted slices and change
  since the last report, active implementers, current and parked issues, current
  and next tasks, and human help. Report about every 30 minutes and at meaningful
  milestones, on request and at handoff. Count the implementing lead and delegated
  implementers; exclude read-only helpers and omit routine evidence inventories.
  Preserve the separate dispatch ceiling and label missing or stale observations.
  Reuse native status reads; add no reporting service, timer or launch gate.
  Keep starts and resumes, including existing reviewers, with the lead so a
  worker cannot independently wake another participant outside the dispatch count.

- Clarify Implement's ready-task dispatch: recheck the existing queue at
  coordination points and before waits, refill useful independent work up to
  eight executing delegated workers, count reviewers and owned jobs, and
  respect lower native/resource limits. Serialize actual conflicting steps,
  skip blocked entries and reuse quiescent workers without batch barriers.
  Align context-management helper lifecycle guidance; add no scheduler or hook.
  Use the accepted plan as the backlog, with a concise existing-checkpoint view;
  derive serial/parallel execution from dependencies and resources. Reconcile
  interrupted assignments and invalidate only affected dependency chains.

- Replace global-context-management's runnable-load admission with measured CPU
  utilization and a 20 percent idle-capacity target. Defer heavy launches during
  spikes for a fixed 60-second recovery window; require two healthy readings to
  recover, and block on timeout or unavailable measurement. Keep running jobs,
  memory supervision and the immediate 2 GiB floor under their existing owners.
  No daemon, shared history store or CPU-driven process termination is added.
  Decode macOS native CPU fractions as integer hundredths, preserving strict
  interval checks without false refusals from unpadded fractional fields.

- Clarify complete-workload CPU admission in global-context-management. A small
  constituent's measured cost does not qualify a new combined batch as light;
  unmeasured work uses the existing fresh CPU guard. Implement reads that owner,
  and paired evaluation cases preserve legitimate measured lightweight work.
  No new threshold, helper, hook or scheduler is added.

- Make Implement's encountered-skill repair route explicit: use troubleshoot,
  canonical isolated source, align-skill, scoped installation and verified
  continuation. Reuse existing authority and preserve guards and repair history.
  At authorized final delivery, reconcile the task delta against the current
  baseline while preserving concurrent edits, branch and staging; verify all
  delivered changes without an implicit commit, push or new repair runtime.

- Prefix every Implement progress/status report with fresh host-local time,
  time-zone label and UTC offset, including brief and completion reports.
  Preserve half-hour active-work reporting and report each complete
  lead-accepted slice; unavailable clock data does not block work. No timer,
  hook or reporting helper is added, and help remains tool-free after loading.

- Correct quoted `cat` file-authoring false positives for literal Git and Python
  writer source. Recognize only bounded, closed leading blocks; retain exact
  destination and shell-tail guards, original secret/danger screening, and the
  existing restrictions on executed Python and unsupported shell forms.

- Correct local shell-guard false positives for fully quoted Python heredocs
  containing literal apostrophes and Markdown. Preserve exact literal arguments,
  original effect/secret screening and shell-tail destination checks; reject
  unsupported dynamic input and inline publication instead of granting scope.

- Correct shared hook false positives for tuple assignments that generate
  fixture credentials at runtime. Require complete native Add-file syntax,
  reject nested text and byte literals, and avoid recursive reference rendering.
  Keep literal credentials and ambiguous edit contexts blocked.

- Add lightweight Implement progress with Done, Active, Blockers and Next.
  Reuse the existing private checkpoint and accepted plan units, distinguish
  partial work and proof boundaries, and explain unknown, stale or reopened
  counts. Report at milestones, on request and about every 30 minutes of active
  work. Status remains read-only; no reporting runtime or extra gate is added.

- Ignore retained SDLC project registrations in passive session reporting, so
  archived watcher snapshots no longer trigger recurring stale-report warnings.
  Preserve historical records and current Implement reporting safeguards.

- Detach all current skill guidance and CI fixtures from archived SDLC owners;
  reject retired phase/merge admission and remove automatic SDLC continuation
  while preserving shared hooks, ownership guards and historical evidence.

### Changed

- Run all Implement repository edits in isolated native Git worktrees, with a
  separate worktree for each writing worker. Preserve the human checkout for
  concurrent edits and commits, integrate worker deltas serially into the lead,
  keep long checks on frozen candidates and promptly refill useful ready tasks.
  No engine, automatic commit or baseline delivery is added. Scoped installation
  recognizes authenticated ordinary worktrees of the same repository, preserves
  source ownership and rejects Git-environment attempts to bypass repair gates.
  Paired specification publication accepts authenticated worktrees of the same
  retired project scope without rewriting historical ownership; active-owner,
  retired-worker and compare-and-set protections remain enforced.

- Align remaining skill evaluation and authoring guidance with SDLC retirement;
  preserve historical ownership without advertising archived callers or gates.

- Deprecate and remove all twenty `sdlc-*` skills from the active source and
  plugin catalogs after uninstalling both host copies. Preserve complete source
  folders externally, including existing edits. Keep shared workflow hooks,
  libraries and historical state; Worktree now owns their source. Make the
  troubleshooting continuation policy self-contained and retire obsolete
  SDLC examples and CI invocations.

- Separate Implement from SDLC: use self-contained coding
  guidance and independent installation, verification and generic support.
  Preserve the existing SDLC skills and their behavior; qualify independence
  using disposable catalogs with every SDLC skill absent.

- Allow the commit publication owner to verify a missing remote-tracking
  baseline against the exact local intake head in single-branch clones,
  preserving remote-drift rejection and guarded non-force updates.

- Make Implement and SDLC use one lead, bounded verified increments and optional
  independent native workers up to eight. Keep engineering skills on demand and
  preserve acceptance, candidates, failures and remaining budgets.
- Remove mandatory runner/SQLite and full-phase installation prerequisites.
  Keep prior runtime records historical, with a quiescent one-off handoff.
- Replace SessionStart reconnect with bounded report-only session/tool hooks.
  Remove desktop transport; validate safe reports, mark staleness and deduplicate
  for sixty seconds per session. No hook dispatch or idle wake.
- Align entry prompts, phase contracts, installation checks and documentation
  with lead-owned assignment, review, integration and continuation.
- Allow ordinary paired specification publication after an authenticated,
  quiescent migration retires the old workflow lease. Preserve current-proof
  checks, known worker exclusions and document/Git comparisons without restarting
  the former coordinator.

- Include initial phase and setup-recovery regressions in CI and qualify setup
  recovery in the verification catalog. Keep shared HQ fixtures out of unittest
  discovery so Worktree shards collect each test once. Align recovery fixtures
  with current resource sampling, acceptance receipts and frozen final checks.
  Preserve the installer's state-reader dependency in protected repair fixtures
  and keep the SDLC command contract aligned with explicit continuation.
  Reuse the automatic outer lease in initialization fixtures and preserve
  preexisting execution evidence while cleaning injected test files.
  Register real runtime ownership for hook authorization fixtures and keep
  prerequisite projection and coordinator-continuation assertions current.
  Keep admission-basis reconciliation tests on their explicit manual completion
  adapter instead of claiming automatic aggregate delivery.
  Align deterministic verifier fixtures with the current suite inventory,
  native session binding, and private-coordinator continuation contract.
  Run admission fixtures in real owned workspaces, and keep issue handoff and
  synthetic process-contention fixtures scoped to their intended boundaries.
  Preserve real composition evaluators in synthetic lifecycle fixtures, pass
  evaluator run context explicitly, and register standalone statistics runtimes.
  Exercise runtime dispatch, interrupted intake replay, and active-evaluator
  fencing at their current ownership boundaries.
  Initialize real repository and native-session fixtures and report pending
  aggregation for automatically allocated Implement runs.

- Use the authenticated automatic delivery destination instead of a stale local
  default-branch cache during source checks. Preserve explicit manual integration
  guards and verify nonstandard remote defaults and retained human checkouts.

- Allow explicitly requested new PR branches in private execution repositories
  while preserving a dirty caller. Freeze the remote base and absent target,
  retain canonical commit and push gates, and bind the created PR without
  replacing the original authority or absorbing unrelated work.

- Make `sdlc-start --continue` explicit and recover work from existing workspace,
  execution and Git worktree records. Preserve protected archive proof bytes when
  a numeric device observation changes, retaining path/inode, lock and payload
  verification. Report codec failures without misclassifying them as retirement.
  Route prepared initial-TDD environment failures to a counted setup retry at the
  original head and fingerprints; retain prior blocked classifications and budgets.
  Permit exact reviewed completed-test provenance across retained Implement
  instructions and the SDLC state schema, preserving fresh validation requirements.
  Derive prepared setup fingerprints from the retained basis, locked plan and
  canonical pair while preserving extra checkpoint identities. Add authenticated
  queued material-source publication before execution, with exact source/pair and
  managed-commit replay; retain ordinary steering, epoch and replan ownership.
  Stream retained setup inputs within a bounded total inventory so accepted large
  design reports remain included without whole-file memory allocations.
  Reconcile failed setup receipts through failed verification without claiming
  the original cause recurred, and replay terminal receipts without execution.
  Derive clean selected driver unions despite unrelated document conflicts,
  preserving failed full-merge evidence and ordinary composition gates. Bind
  Python keyword-reference screening to complete Git postimage syntax so
  multiline calls pass without exempting literals or bare assignments.
  Verify retained draft-repair events against their authenticated revision prefix
  after later seals, preserving strict current inventory checks and all receipts.

- Make SDLC public start/continue HQ-only, with a separate coordinator and optional
  project-folder discovery. Rebind HQ independently, reserve one successor launch,
  recover historical author/worker effects through qualified owners, and preserve
  original evidence and repair accounting across sessions.
  Retire observed failed children only before a claim journal, authenticate
  fresh-start role records before phase initialization, and inspect skills-source
  provenance independently of a product repository's scoped Git environment.
  Resolve packaged adoption provenance through the authenticated logical catalog;
  preserve the original producer and terminal evidence when closing retained work.
  Publish the accepted paused global checkpoint through a replayable resume journal,
  preserving counters and rejecting later controls or inconsistent checkpoint state.
  Forward corrective worker regression evidence during recovery, and prove
  never-launched allocations without changing assignments, attempts or capacity.
  Preserve fresh intake and authenticated prephase leases during recovery readiness.

- Let explicit Implement continuation transfer coordinator metadata for a
  registered owned run awaiting runtime adoption; SDLC uses the separate HQ and
  coordinator claim. Preserve pause, input/policy state, plans and repair budgets;
  require explicit adoption before allocation or execution.

- Allocate owned Implement and SDLC workspaces before specifications or other
  repository writes, retaining committed input independently of human branches.
- Reconcile delivery against the current human branch or an owned fresh-default
  destination; bind validation to destination generations and journal promotion
  and cleanup without run-long source reservations.
- Pin run runtime bundles and allocate reviewed support repairs in owned source
  worktrees. Package through the supported installer and adopt explicitly at
  quiescence, preserving historical evidence, pause and repair budgets.
- Preserve Git index timestamps during exact support-repair commit previews so
  same-size edits inside Git's timestamp window cannot be silently omitted.
- Package sealed repair revisions from their committed file inventory and modes;
  exclude ignored working files, retain required runtime references, and resume
  interrupted copies without losing executable permissions. Recheck allocation
  authority under the repair lock.
- Bind executable modes in initial runtime bundles as well as repair bundles.
  Emit Python helper commands with bytecode writes disabled, including returned
  steering commands, to preserve immutable catalogs in fresh processes.
- Complete interrupted delivery-destination creation before reselection, and
  reject symlinks or retained Git registrations when verifying destination cleanup.
- Finalize an interrupted completed promotion before rebuilding its candidate,
  preserving later human commits. Record workspace inspection children under
  the original author or material-adoption custody before launching them.
  Report incomplete automatic delivery before reading its final receipt.
  Bind issue handoff and UAT eligibility to the verified combined delivery,
  retaining the original execution evidence separately.

- Synchronize the Worktree liveness lock regression after acquisition unwind
  and before retry, preventing the probe from racing valid lock ownership.
  Retain real-process contention, lock-release and exactly-once body assertions;
  production lock and retry behavior is unchanged.

- Add explicit historical recovery supersession with exact original/successor
  identities, authenticated evidence, operator-only issuance and expiry checks.
  Preserve failed CI and uncertain journals; current PR, CI and release gates
  remain unchanged. Missing disposition evidence blocks only its target.
  Include the recovery helper in the closed protected-merge support group.

- Exclude scheduled and workflow-completion journals before downloading manual
  retry evidence. Preserve revoked-operator history, uncertain-dispatch guards
  and exact-result checks while reducing retained-history scan costs.

- Preserve the real index timestamp in temporary commit previews so Git's
  cached file metadata cannot hide same-size edits. Keep exact reviewed-tree
  checks, private preview ownership and real-index preservation unchanged.

- Add explicit, journaled recovery for one failed result-CI run after its causal
  repair, retaining original merge identity, failed history and publication gates.

- Repair CI fixtures to use execution-scoped phase state, authenticated impact
  ancestry, explicit worker ceilings, per-issue repair budgets and owner-private
  locks without weakening production validation or cleanup guards. Align
  statistics task identities, complete document-program capability coverage,
  and verifier expectations with the current publication and repair contracts.

- Verify retained resource-isolation source through its complete owning proof
  during readiness, preserving original byte hashes and detecting proof drift.
  Distinguish narrow Python reference/generation expressions from embedded
  credentials while retaining document screening and secret rejection elsewhere.

- Add a counted completed-candidate dependency-pin repair with distinct check
  and correction provenance, actual Git merge projections and exact literal
  digest edits. Require fresh final validation before restoring the suspended
  repair; retain full aggregate validation, immutable history and existing
  budgets. Reconcile unrelated source advances without an automatic repair charge.

- Stream native transcript verification over a stable initial prefix instead of
  rejecting an entire growing archive. Preserve file and ancestry checks,
  complete-prefix identity and duplicate detection, bounded selected evidence,
  and historical terminal receipt equality after benign append.

- Avoid secret-screen false positives for exact Python name references in
  complete added files from the native patch tool. Bind the exemption to actual
  tool provenance and bounded syntax, preserving literal/provider checks and
  conservative screening for partial edits and other tools.

- Add counted repair for an unlocked replacement plan's single extra blank line
  after completed-candidate TEST sealing. Preserve original diagnostic provenance,
  task and acceptance definitions, sidecar boundaries and the pending TEST repair;
  require the same lint command to pass before ordinary parent restoration.
  Permit an exact reviewed helper-only delta for diagnostic intake without basis
  adoption; retain the corrected distinct-plan replan requirement.

- Add an explicit automatic delivery-target handoff: retain original run and
  child provenance, create a fresh isolated branch from the current remote
  default at final aggregation, preserve the human checkout, and release only
  the validated result after cleanup for separately authorized publication.
  Keep ordinary repository-wide staging and current-branch publication; align
  SDLC commit ordering with superseded waves and protected historical retention.

- Dispatch the initial-TDD author executable through its canonical owner module
  so cross-owner subject and custody identities agree. Preserve exact foreign
  subject checks and native terminal closure requirements.

- Permit exact read-only Git ancestry checks in initial-TDD author preflight
  and retain bounded rejected-command identities before denial. Distinguish
  authentic failed-prefix quiescence from successful inspection and data custody.

- Parse recognized Python standard-input scripts before extracting paths from
  comments and static multiline strings. Preserve source-encoding checks, literal
  path restrictions, and existing secret, Git and dangerous-command guards.

- Use the existing combined candidate-admission owner once during composition
  preparation. Preserve its lock scope, complete basis and delivered-history
  proofs, input-fence error precedence, Git and resource checks; reuse ends
  with the current operation.

- Correct inherited delivered test drivers through a counted completed-candidate
  TEST revision. Preserve delivered history and original check definitions;
  require a distinct plan and fresh final and aggregate validation on the new tree.
  Allow the three reviewed paired-publication implementations and the existing
  exact coordinator skill in its typed helper bridge; ordinary helper
  restrictions and product-instruction exclusions remain unchanged.

- Revalidate an immutable published TEST carry as historical evidence after a
  later basis change. Preserve exact original acceptance and native admission,
  current quiescence and ordinary first-publication authority.

- Add typed initial-TDD data custody with original child and native terminal
  evidence, exact file CAS and disjoint peer admission. Keep ordinary authoring
  observation conservative and retain unresolved interruptions without replay.

- Join reviewed historical authors and a fresh closed capture in the material
  adoption owner. Preserve canonical paired publication, managed commit, objective
  and epoch transitions, all authored bytes, fixed planning and strict resumption;
  interrupted effects require complete original postconditions before reconciliation.

- Admit optional reviewed checkout-local final validation with durable evaluator
  custody and bidirectional worker/runtime compatibility. Preserve global defaults,
  original acceptance, counted recovery and unknown-runtime exclusion.

- Remove adjacent duplicate prior-wave and repair-history verification during
  wave preparation. Preserve active repair authority, plan-review order, rejection
  and cancellation behavior without a persistent cache or changed admission gates.

- Release the project lock during successful wave completion's fresh retained
  inventory while keeping execution exclusion. Bind complete owner read sets and
  recheck the original caller and current authority before publication. Make
  project-to-execution acquisition one-attempt, preserve acquisition-only worker
  waits and the done-wave replay cut, and keep failed-wave completion serialized.

- Report protected-archive activity-lock contention as `WORKFLOW_BUSY` through a
  typed codec error. Keep invalid locks and archive or recovery proofs as
  `RETIREMENT_REQUIRED`, without adding waits, retries or cached verification.

- Remove the duplicate canonical-input read from successful factory candidate
  admission. Keep one final fresh check and the original input-fence error
  precedence on expected binding failures; preserve publication, epoch and lock
  guards without reusing verification across calls or effects.

- Return a bounded owner-review hint when pending repair review otherwise leaves
  a prepared execution without an action. Preserve blockers, specific actions,
  independent-work priority and normal allocation authority.

- Verify each completed protected-successor attempt once per traversal and
  recheck observed phase and history records before returning. Preserve archive
  locks, independent recovery proofs and fresh verification on later calls.

- Preserve the classifier CLI's shared exception identity so expected workflow
  lock contention returns its structured error and exit code 2. Keep unexpected
  errors visible and retain all existing transition and repair guards.

- Avoid duplicate basis and readiness verification during prerequisite slot
  refill before its first state change. Keep the same owner locks and fresh
  verification after writes and in later operations, without a persistent cache.

- Exclude a proven repair-gated same-run wave from worker fairness when normal
  allocation completed with physical reservations but no worker slots. Preserve
  physical charges, queue position and repair history; verify the frozen plan,
  unchanged commit and absence of partial effects under project-before-capacity
  locking. Unknown authority, active work and other runs retain existing fairness.

- Define classifier-owned prerequisite work before repair revalidation when
  frozen remaining tasks must establish the final integration commit. Preserve
  the untouched cursor, every gate, lifetime budgets and ordinary concurrent task
  and wave guards; reject stale admissions and revalidate at the final commit.

- Preserve eligible original admitted peers prospectively across test revisions
  using independently recoverable committed-content evidence. Fresh tasks retain
  exact claims and checks, rerun acceptance, and journal materialization and
  interrupted-start restoration without transferring an old pass.

- Define a protected diagnostic-retirement successor with bounded private
  capture, independent recovery before and after removal, durable attempt locks
  and resumable publication. Preserve historical evidence and repair budgets;
  release physical capacity only through the qualified owner. Source integration,
  installation and live activation remain separately verified boundaries.

- Route an exact between-waves preparation caller project-selection conflict
  through counted preparation repair. Preserve both existing wave-preparation
  validation routes, current authority and quiescence guards, historical worker
  evidence, suspended repairs and their budgets; keep project proximity checks.

- Specify private result and evidence creation in worker launch contracts, with
  `0700` directories, `0600` regular files and bounded result JSON before its first
  read-only check. Preserve strict file validation, earlier evidence and all
  blocked-handoff and coordinator-recovery requirements.

- Use the current run's fresh native-capacity observation in dispatch status,
  retaining other active runs' recorded constraints and all held worker counts.
  Allocation remains subject to reservation-owner checks.

- Scope execution cleanup diagnostics to that execution before verifying retained
  candidate content. Preserve fresh selected-candidate proofs and identity checks,
  unfiltered run-wide recovery inventory, and all admission and release guards.

- Return resource-only empty-wave deferrals before expensive basis and claim
  verification. Preserve interrupted-reservation replay and every positive
  admission check; omit statistics reprojection only for the explicitly marked
  mutation-free deferral, retaining bounded timing observations. Describe arming
  denials as combined native or host-resource limits instead of attributing
  CPU or memory pressure to exhausted native slots.

- Keep ordinary replacements after a test revision scoped to their own task
  acceptance. Retain incident-wide regression obligations with the counted
  repair owners instead of requiring every independent task to claim a sibling
  or final-gate result; preserve strict post-evaluation corrective contracts.

- Reject Claude managed instructions hidden inside fenced Markdown examples
  during configuration validation, while preserving ordinary examples outside
  the active instruction block.
  Correct the native template's conditional AGENTS.md discovery guidance for
  Claude Code 2.1.277 and later.

- Permit exact sealed test-revision candidate retirement beside positively
  isolated assigned or running peers. Preserve fresh-basis, archive, termination,
  resource and replay proofs; keep global quiescence for uncertain ownership
  and other revision kinds.

- Bind planning prerequisites to their consuming task or acceptance boundary,
  allowing independently testable work before later integration inputs are
  available while retaining every mandatory integration and delivery gate.

- Exclude generated Python bytecode and cache directories from skill
  synchronization, preserving destination caches during scoped reinstalls.

- Avoid treating quoted tilde prose as a home-directory operand when shell path
  inspection falls back to whitespace tokens. Preserve normal path resolution,
  actual home operands, slash-bearing targets and subsequent hook policy checks.

- Allow a stopped slice's test-only revision to proceed beside independently
  owned peer work when frozen claims, checkout identities, execution authority
  and runtime ownership prove isolation. Shared helper changes and ambiguous
  effects still require global quiescence; replay preserves exact retirement
  evidence and never releases a peer's reservation.

- Include baseline-selected assignment lineage in factual statistics so a
  retained blocked result is reported as blocked. Preserve reservations and
  distinguish workflow claims from independently observed native execution.

- Extend the existing counted test-revision helper adoption to exactly proven
  stopped mixed waves, retaining admitted results and blocked candidates as
  history. Require complete global termination, admission and resource evidence;
  preserve exact partial-retirement and journaled-commit replay without carrying
  acceptance into replacement tasks.

- Keep authenticated native-capacity observations available during lifecycle
  admission, and wait for worker startup, recovery claim, heartbeat and task-acceptance lock
  acquisition without replaying effects or weakening current authority and
  resource checks. Preserve interrupted acceptance evidence through contention.
  Queue distinct acceptance requests when both trial slots are occupied,
  rechecking authority before admission and retaining the two-trial limit.

- Preserve both task and slice concurrency as separate scheduling dimensions;
  retain blocked native trials and their original acceptance obligations.
  Adopt helper changes across exact stopped cohorts and bind reviewed peer
  recovery to qualified operations under the original repair charge.

- Give proven baseline import-order failures an explicit reviewed validation
  correction, preserving ordinary AST equality, test behavior, comments and
  exact formatter provenance.
  Preserve stopped, uncommitted candidates and their task and criterion IDs
  through a separately authorized baseline transaction with exact Git replay.

- Preserve each execution's frozen impact proof across a semantically identical
  peer settlement, while retaining current authority, ancestry and basis checks.

- Align steering and documentation phase instructions with concurrent independent
  slices, shared run limits, frozen dependency waves and one aggregate writer.

- Avoid duplicate admission-proof traversal when preserving completed program
  slices, retaining fresh completion verification and all historical integrity
  checks on each observation.

- Report unsealed initial test preparation as the coordinator's next action,
  preserving runnable-peer priority and queued counts without suggesting a
  premature wave launch.

- Separate task and common wave checks from complete final acceptance, allowing
  component waves before dependent integration without weakening source coverage,
  aggregate composition or delivery. Preserve frozen historical check records.

- Repair bound-checkout SDLC continuation and distinguish indexed slice outcomes
  from run-wide stop controls. Expose actionable dispatch-cycle and underfill
  observations, retaining planning during temporary heavy-admission pressure.
- Add shared sampled host-load admission for new heavy work while preserving
  frozen memory policy, healthy workers, incident history and repair budgets.

- Qualify current-contract recovery workers for protected retention through
  ordinary delivery, preserving failed history and physical capacity charges.
  Supersede quiescent successful compositions through counted helper-only repair
  evidence, preserving their receipts and requiring fresh validation.

- Expose unregistered program slices and observed prerequisite waits to the
  coordinator's bounded planning lookahead. Release the redundant composition
  CLI lock during evaluation while preserving exclusive aggregate publication
  and ordinary admission authority.

- Retain validation results through finalization lock contention, preserve
  original interruption evidence and reconcile exact orphan producers through
  counted, independently observed termination without manufacturing acceptance.

- Restore a retained parent after an exact provisional UNKNOWN observation is
  diagnosed, using completed current-contract evidence and immutable adjacent
  frames without rewriting history, accepting unrelated events or renewing budgets.

- Reconcile evidence-only canonical prose across completed factory candidates
  through one immutable cohort transaction, preserving original acceptance,
  incident history and budgets while requiring fresh candidate validation.

- Preserve running validation during temporary lifecycle-lock contention after
  execution-owner error translation, while retaining authority-revocation stops
  and immutable interrupted-operation evidence.

- Add explicit current-contract recovery generations for retained incidents:
  preserve causal history and lifetime budgets, verify current authority before
  effects, and require fresh corrective plans with unchanged original checks.

- Recover lost tool inputs and outputs from retained native session
  transcripts before any `BLOCKED_MISSING_EVIDENCE` outcome: search the
  implicated transcript window, cite exact file and record coordinates,
  redact secret-shaped values, and name the archives in the blocked report.

- Make blocked troubleshooting and SDLC handoffs actionable: state execution
  status, failure steps and safe errors, evidence to review, actual budget use
  and stop reason, and any specific operator input needed for continuation.
  Route every distinct coordinator, wave or task issue through Troubleshoot
  triage while retaining its existing repair ledger, attempt definition and
  evidence gates; add no separate diagnostic budget or default time cutoff.

- Diagnose frozen failures under their verified historical planning basis;
  require current epoch, objective, program and dependency checks before counted
  repair admission, preserving immutable history and replay authority.

- Finish interrupted recovery re-deferral through an exact pending-operation
  proof for shared integration retention; preserve ordinary execution guards,
  history and repair allowances throughout replay.

- Allow read-only helper review for an exactly verified deferred slice while
  preserving its execution freeze and all predecessor delivery checks. Return
  the helper delta and prospective basis digest through the canonical context.

- Add explicit coordinator recovery for deferred unresolved work: frozen
  diagnosis, causal counted admission, immutable replay and re-deferral, and
  original-oracle resolution separate from delivery. Preserve historical
  candidates, suspended repairs, invalidations and issue allowances. Add
  bounded reference-only checkpoints and secret-screen rule/location metadata
  without retaining matched values or expanded commands.

- Explain compact SDLC trees with short, screened task-purpose excerpts, derived
  slice scope and wave batch sizes. Replace ambiguous Outside view counts with
  hidden history, deferred detail, display-limit records and separate dependency
  links. Reconcile retained task history consistently without model calls,
  extra repository reads or changes to scheduling and delivery authority.

- Require canonical worker basis at failure capture before event publication.
  Add a counted, immutable correction for older TEST captures missing only that
  identity, derived from the selected assignment and blocked result. Preserve
  original events, helper reviews, inherited invalidations and ordinary parent
  restoration; qualify the original test preparation and replacement acceptance
  separately from metadata correction. No alternate-key alias or receipt rewrite.

- Extend `create-document` with researched resume and portfolio styles,
  dedicated HTML starters and native DOCX guidance. Add exact `--num-of-pages`
  control; omitted or bare counts let the agent decide. Make omitted appearance
  and format preferences automatic, and restrict `--length` to qualitative
  depth. Validate effective selections and rendered page counts, with focused
  regression tests and expanded trigger/quality cases.
  Reject malformed source values and report unresolvable home paths without
  tracebacks; include PDF inspection dependencies in HTML-only preflight.

- Add concise SDLC milestone summaries to existing statistics notifications and
  read-only status. Terminal clients use a compact ASCII tree; Mermaid uses plain
  rectangles, wrapped labels and at most 16 nodes and 18 edges without unsupported
  styling. Qualify the Codex terminal renderer separately from browser Mermaid.
  Show actual frontier membership, dependencies, recorded deliveries and workflow
  claims with explicit omissions and native-liveness limits. Recognize documented
  phase outputs and diagnosis; suppress heartbeat-only repeats. Display canonical
  execution milestones, including TDD sealing, pending revisions and cleanup,
  without implying new workers or completed deliveries.

- Preserve sealed TEST invalidation continuation for caller-only repair ancestry.
  Retain every pending gate and the caller's separate original-operation proof;
  keep full original-check mapping for receipt-bound environment parents. Add
  explicit completed-helper review after normal quiescent settlement, including
  a last accepted documentation wave, without phase migration or task replay.

- Preserve canonically verified deferred work through ordinary material steering,
  wave retirement, run resumption and cancellation. Reverify its immutable proof
  before excluding historical executions; retain their candidates, issues,
  budgets, bases and physical resources. Keep live-writer, runtime, validator
  and current-basis checks for all other unfinished executions.

- Preserve stable task IDs when ordinary future replanning removes resource-free
  future tasks. Accept canonical positive IDs in increasing numeric order with
  gaps, while retaining history, acceptance-policy and resource checks. Update
  planning guidance to append genuine replacements without renumbering or dummy
  tasks; post-evaluation correction remains append-only.

- Verify deferred peers during typed baseline revision preparation and replay;
  retain live-writer, evidence-integrity and runtime guards before effects.
  Extend exact reviewed helper adoption to the existing stopped test-revision
  owner, binding its counted TEST event and selected blocked assignment without
  rewriting historical basis, launching another worker or dropping obligations.
  Also bind candidate design-impact settlement and its execution-bound consumers
  to an explicit registered execution; preserve aggregate default and reject
  invalid selectors without fallback. Recover an interrupted authoring checkpoint
  only after proving its journaled clean direct-child commit; retain strict HEAD
  validation for ordinary immutable-basis reads.

- Preserve the full prelaunch context identity across CLI redaction with an
  explicit owner-computed digest. Verify the serialized CLI-to-intake path and
  reject projected or tampered identities without exposing private task bodies.
  Verify scoped installation, corrected native intake, reviewed assignment
  adoption and the original first arm/claim; retain the earlier rejected intake
  and close only the workflow repair, without transferring product acceptance.

- Add counted prelaunch helper adoption for a sole unarmed assignment, preserving
  original evidence and requiring the actual first worker claim before completion.

- Count worker-launch capacity from the existing verified active inventory.
  Retained deferred allocations no longer exhaust the native-slot counter;
  dispatched peers still consume capacity before they claim their tasks.
  Preserve deferred proof, shared reservation and memory checks at launch.

- Allow the existing unresolved-candidate owner to defer a verified stopped,
  blocked allocation. Freeze current result, native termination, task/wave and
  candidate evidence before releasing worker and scheduling slots; retain
  physical worktree charges, repair history and original acceptance. Independent
  validation and dispatch require exact deferred proof and complete capacity
  reconciliation. Source regressions cover interrupted release, tampering,
  missing/foreign evidence, active peers and actual independent validation.
  Verify scoped Codex installation, original stopped deferral, independent
  candidate helper settlement, original validation and counted repair completion.
  Preserve every unresolved issue, historical acceptance and downstream gate.

- Support helper recovery for the sole remaining stopped task in a wave with
  already-admitted peers. Preserve their exact acceptance and assignment history;
  require explicit immutable peer proofs through the reviewed helper chain for
  later integration. Other active or reserved tasks and ready peers in the wave
  remain excluded. Eight new cases, existing helper regressions and thirty-two
  composed classifier cases pass, including interrupted-publication replay and
  nested obligation preservation. Verify scoped Codex installation and native
  support recovery, typed test intake, separate test repair, original acceptance,
  parent restoration, admitted-peer integration, combined validation and cleanup.
  Preserve failed observations and every downstream validation obligation.

- Extend typed post-seal plan-failure intake to exact resource-review refusals,
  retaining failed caller evidence, both plans and complete proof inventories.
  Preserve separate helper/plan accounting, unallocated future declarations,
  immutable revision history, global quiescence and normal replanning authority.
  Qualify 32 distinct source cases and exact retained-input compatibility.
  Verify scoped Codex installation, original native intake and ordinary helper
  completion while retaining the failed plan, old basis and pending parents.
  Separate plan correction and original product acceptance remain required.

- Support exact obligation continuity from a successful initial plan correction
  to its interrupted preparation validation repair. Preserve nested helper
  repairs, immutable failed inputs, counts and all downstream checks. Keep
  original-operation verification separate from this typed continuation, and
  reject oversized continuation transitions before writing completion records.
  Verify scoped installation and native corrected-plan preparation followed by
  parent restoration, retaining failed inputs and every downstream gate.

- Resolve omitted preparation capacity through the selected run policy instead
  of comparing an absent CLI value with an integer. Preserve explicit capacity
  validation, frozen policy identity and ordinary resource admission.

- Permit exactly reviewed future dependency changes across verified quiescent
  completed, deferred and clean unallocated candidates. Preserve registered rows,
  acceptance, unresolved evidence and budgets. Retained candidates require
  explicit epoch rebinding and a distinct locked plan before admission; no
  deferred-work resumption or acceptance is implied. Qualify eight distinct
  source cases, genuine old-layout completed history, three host profiles and
  pinned package copying; retain fixture failures. Verify scoped installation,
  native future-edge adoption and three useful product workers implementing
  concurrently. All three task results passed ordinary admission, integration
  and combined wave validation; full product delivery, eight active workers and
  measured speedup remain separate claims.

- Add explicit reviewed resource scopes for independent source work while
  retaining ordinary global singleton exclusions and runtime leases. Add a
  read-only initial TDD authoring admission for a separate unallocated candidate.
  Align coordinator instructions around preparation progress, current native
  capacity evidence and prompt refill. Qualification and actual product overlap
  remain separate from the configured ceiling of eight workers.
  Qualify 44 joint regression cases and five-skill discovery/copy/repeat/isolation;
  retain negative controls and source-review corrections before installation.
  Verify five scoped installations and independent installed/retained-history
  parity, normal native scoped replanning and the original initial-test
  authoring observation; useful product-worker overlap remains a separate check.

- Correct task claim inventory after reviewed helper recovery: validate the
  selected assignment, its immutable revision lineage and admitted result while
  retaining the original task assignment as provenance. Reject unexplained
  assignment mismatches without replaying completed work or changing history.
  Verify the scoped installation, original native inventory and queued
  preparation while preserving retained worktrees and prior repair history.

- Separate candidate worktree capacity from current task writer reservations.
  Bind the conservative active-task and registry union to frozen plans and
  assignments, reconcile interrupted allocations, and recheck worker entry.
  Preserve active singleton/shared-file exclusions and complete aggregate checks.
  Batch complete Git source reads with exact object/byte validation and unchanged
  private-index, filter and acceptance checks. Qualify source timing and native
  concurrency separately from installation and product throughput.
  Verify 18 final claim/candidate cases, seven existing lifecycle cases and
  complete snapshot/acceptance regressions. Matched snapshot medians improved
  from 94.111 to 2.846 seconds; eight actual native claims and aggregate outputs
  passed in a disposable fixture, with one retained caller failure and recovery.

- Clarify the shared worker stop boundary: optional read-only discovery misses
  and rejected observer arguments before execution can be resolved within the
  same authorized scope. Preserve failed validation checks, blocking review findings,
  runtime and authority failures, missing required evidence and uncertain effects
  as coordinator-owned blocked handoffs; retain all prior failures and counts.
  Verify focused regressions, scoped installed parity and a fresh native recovery
  through original acceptance, termination and runtime cleanup, with no check retry.

- Add a bounded read-only SDLC dispatch view and coordinator observe/intake/refill
  guidance. Report shared reservations, memory/native limits and unknown state;
  retain admission-before-release and all dependency/claim barriers. Add bounded
  future-task decomposition guidance and real-Git eight-slot refill coverage.
  Verify seven new real-Git cases and 108 neighboring checks, preserving the
  original sequential launcher. Verify scoped installation, a fresh native
  dispatch read and normal unchanged-plan adoption followed by full combined
  validation. Preserve the interrupted trial and prior task evidence; live
  eight-worker throughput remains unmeasured.

- Admit candidate capacity before freezing its preparation base. Add explicit
  coordinator retirement of an exact stranded, unadmitted base with retained
  bytes, interrupted-operation replay and execution/resource-history guards.
  Preserve normal source-drift checks and migration/shared-file conflicts.
  Verify scoped installation and native retirement/replay while retaining the
  blocked candidate's original preparation check until its conflicts clear.

- Correct the task-acceptance example to keep `purpose` on the criterion only.
  Load the documented JSON through the real policy reader in regression checks
  and retain rejection of criterion metadata inside a command definition.
  Verify scoped installation and successful loading of corrected plans through
  the installed readers, preserving the original rejected inputs.

- Support canonical skill and output-checkpoint phase tokens. Add reviewed
  in-place helper continuation that preserves an unaffected revalidation prefix
  as historical evidence after actual corrected checkpoint publication. Bind
  exact source changes, immutable bases and all inherited obligations; preserve
  crash replay, ordered fresh gates and later archival without rewriting PASS.
  Verify scoped installation and native publication/completion that retains seven
  original checks without replaying product implementation.

- Scope SDLC communication to HQ, the current coordinator and assigned workers
  or support helpers. Permit only HQ-managed shared-file conflict exchanges
  across sessions; preserve receiver identity checks and distinguish workflow
  routing policy from native message-delivery isolation.
  Verify the final scoped installation and fresh coordinator instruction reads,
  preserving completed deliveries and unrelated installed payloads.

- Add `create-document` for themed documents, reports and presentations in PDF,
  portable HTML, editable DOCX/PPTX and Markdown. Support multiple exports,
  researched theme inspiration, semantic visual controls, native authoring
  seeds, safe export/inspection helpers and explicit render-verification limits.
  Publish completed PDF exports without replacing concurrent files, keep native
  Office checks independent of browser availability, and run helper/browser
  regressions and HTML-contract parity in skills CI.

- Preserve receiptless coordinator-caller obligations separately from worker
  replacement verification, and support explicit reviewed helper follow-ups
  after phase adoption without rewriting assignments or dropping gates.

- Make HQ responsible for shared SDLC skill/helper repairs and bounded
  post-install observation with `troubleshoot`. Keep run transitions and repair
  accounting with the coordinator, preserve failed trials and lifetime budgets,
  and verify installed operations beyond file parity without adding worker-test
  approval or another mandatory agent layer.

- Keep completed acceptance checks in their original trial while waiting for
  receipt publication. Recheck the candidate after acquiring the lock, preserve
  actual publication failures, and retain the two-trial admission limit.

- Preserve original environment verification across sealed test revisions with
  reviewed replacement acceptance, native admission and complete inherited gates.
  Bind repair counts to immutable dispatches, and require an explicit reviewed
  phase-upgrade proof when a completed replacement retains an older helper basis.
  Keep original tasks, failures, acceptance receipts and repair allowances intact.

- Add execution-scoped SDLC phases and concurrent independent candidates with
  one exact-head aggregate writer. Keep agent steering separate from deterministic
  workflow authority, and let assigned workers execute their own authorized tests.
- Add run-wide SDLC worker defaults of eight, explicit capacity upgrades, fair
  shared reservations and identity-first native launch contracts. Preserve
  retained-resource charges, memory admission and immutable historical policies.
  Qualify native activation and a reviewed future dependency revision while
  preserving all required coverage and completed receipts. Register two ready
  execution phases without treating readiness as measured live throughput.
- Queue shared contract changes behind quiescent epochs, preserve old candidate
  bindings and require fresh planning before resumed work. Review future program
  dependency changes without dropping source obligations or rewriting started work.
- Validate incoming and incorporated checks on every composed tree, preserving
  original candidates and failed evidence. Keep native throughput claims separate
  from source tests and installer parity.
- Adopt a quiescent integrated execution's old phase state through an explicit
  journal before final factory activation. Preserve its checkpoint, repairs,
  policy and task evidence; helper settlement and completed-task proof stay
  separate from worker or retry authority.

- Validate a corrected rejected plan without inventing another task. Retain its
  original append-only proof and checks; permit only duplicate criterion IDs on
  unadmitted new tasks to change before normal execution-owner admission.

- Add counted diagnostic intake for rejected replacement-plan criterion IDs
  after a sealed revision and before a future wave exists. Preserve old task
  policies, stopped candidates, original failures and all pending repair budgets;
  reviewed helper drift grants no worker or basis authority. Retain an earlier
  undispatched plan interruption when typed owner-gap completion restores the
  exact sealed parent, with immutable proof and unchanged plan obligations.

- Scope historical retained-wave runtime checks to the exact retained
  assignments. A later wave or slice can verify its active lease while current
  admission, retirement and completion still require their existing quiescence.
- Bind reviewed helper adoption to the immutable blocked receipt and assignment
  basis, preserving counted repair, candidate, termination and fresh-claim gates
  without depending on optional checkpoint fingerprint projections.

- Bind every repair revalidation gate to the verified promoted head after
  completed promotion and cleanup. Preserve active integration behavior,
  inherited gate order, fresh owner evidence, fingerprints and immutable history.
  Source checks, scoped installation and native ordered-gate continuation are
  verified separately, including the final local-delivery owner.

- Run frozen delivery-admission commands from the promoted Git root for nested
  projects, matching task and wave validation without changing arguments,
  acceptance criteria or selected-project source proofs.

- Add read-only quiescent post-source diagnostics for counted steering failures.
  Preserve sealed history, old plan/basis, stopped candidates and original SPEC
  obligations; helper reviews do not adopt a basis or launch workers. Increase
  complete readiness inventories to 4096 files while retaining traversal,
  per-file and four MiB receipt limits without pruning repair history.
  Qualify installed typed intake and parent restoration, the original 303-input
  retry and subsequent 305-input readiness issuance. Keep later planning,
  basis adoption, worker execution and product acceptance as separate gates.

- Add counted authored-source amendment for manifest/provenance dependencies.
  Preserve preparation, semantic publication and failed candidates; derive only
  bounded maintained digest updates and require fresh original-validator success
  before the normal seal. Reviewed helper adoption changes no product bytes.
  Qualify installed counted amendment, original-validator retry and native source
  sealing; retain separate replacement, carried-verification and product gates.

- Support counted private design-draft formatting repair during an unchanged
  pending source revision. Bind exact failed evidence and parent authority;
  append reviewed helper-adoption receipts without rewriting preparation or
  basis, and restore the specification repair before publication or sealing.

- Store validated source-bundle projections in source-revision receipts,
  preserving all obligation hashes and full manifest/program validation while
  binding duplicated collections by digest and count. Keep the four MiB record
  bound and verify complete transactions at thousands-of-obligations scale.

- Add journaled source-input revision for counted specification gaps, preserving
  original manifests, failed candidates and complete obligation bases. Carry
  unresolved environment verification to an explicitly bound replacement task;
  require producer acceptance and normal completion, and retain added design
  gates through every ancestor without rewriting classifications or budgets.

- Include the exact existing implementation-workflow instruction in reviewed
  helper replacements so candidate-test recovery guidance remains consistent.
  Require before/after identities and unchanged product contracts; preserve
  separate diagnostic observation, counted adoption and native recovery.

- Support bounded independent nested repairs and typed recovery for defects in
  worker-authored candidate tests. Verify exact stopped evidence and eligible
  in-claim test bytes before admission and recovery, preserve protected inputs
  and normal post-claim edits, and retain ten attempts per issue. Add reviewed
  stopped-worker intake for honest source-first bootstrap without changing old
  assignments, spending history or acceptance requirements.

- Admit recurrence of a suspended validation issue as a fresh child under the
  verified ancestor's lifetime allowance, preserving observations, pending parents
  and immutable history. Revalidate exact reviewed stopped-task proof across
  helper-only updates without adopting assignments or granting worker authority.

- Admit stopped diagnostic evidence after failed helper qualification while
  retaining the selected old basis. Bind immutable completion and observed
  helper-only drift, recheck at capture/classification/dispatch, and preserve
  normal reviewed adoption and all worker execution guards.

- Record introduced helper regressions as unsuccessful SDLC qualification only
  with exact immutable review, fresh blocked result and termination, unchanged
  candidate and no original-oracle reservation. Preserve repair spend, parents
  and invalidations; require fresh diagnosis and counted recovery. Restore the
  existing diagnostic-sidecar owner and keep command collection in its own module.

- Preserve bounded command-stage diagnostics after process quiescence using only
  JSON-line ordinals, integer exit codes and fixed outcomes. Reject malformed or
  oversized projections without changing acceptance, retain full stream hashes
  and counts, and keep raw output out of receipts and exception observations.

- Distinguish exact standard OAuth field-list prose from literal credentials in
  Worktree and native hook screening. Preserve quoted and standalone assignment
  rejection, fixed provider/key patterns, subsequent matches and streaming bounds;
  add focused source and native-hook regressions without file exemptions.

- Add typed mechanical baseline revision for counted validation defects, with
  exact formatter inputs/output, AST/comment preservation, reviewed behavior,
  immutable failed candidates and normal Git sealing. Admit an exact reviewed
  helper-only closure without a synthetic worker claim; preserve old basis and
  assignments until fresh corrective planning. Reject active-wave claim overlap
  and keep baseline seals separate from validation-plan review history.

- Preserve sensitive or oversized superseded candidates through verified
  protected retention, with streaming fingerprints and charged physical capacity.
  Admit replacement promotion and subsequent work only with exact retained
  evidence and available capacity; keep cleanup and incomplete outcomes truthful.
  Classify quiescent between-waves validation failures through the existing
  per-issue repair owner without changing budgets or historical dispatches.

- Run frozen acceptance command criteria from the repository root for nested
  projects, preserving command arguments and the separate container project scope.

- Add guarded helper-only recovery for a counted validation failure in an exclusive
  blocked task wave, retaining old assignments, immutable failure evidence and
  repair spend. Bind reviewed helper changes and unchanged candidate/acceptance
  inputs before normal fresh-worker recovery. Screen new source against the exact
  admitted assignment base while retaining whole-tree snapshot verification.

- Report adopted per-issue repair statistics without a feature-wide ceiling;
  preserve immutable dispatch counts and reject stale or incomplete controls.

- Unify SDLC and Troubleshoot repair accounting at ten attempts per distinct
  issue within a feature. Preserve immutable spend across recurrence and fresh
  sessions; queue unresolved issues, freeze failed candidates, continue eligible
  independent work and retain honest incomplete outcomes. Add explicit existing-run
  policy adoption, prepared TDD lint recovery, durable standalone issue evidence,
  and final unresolved review without automatic budget renewal. Preserve authority,
  resource, explicit deadline and delivery gates; remove independent phase and
  source-drift retry stops.

- Stream complete workflow Git content checks with bounded line storage instead
  of rejecting large aggregate diffs at the capture limit. Preserve secret
  matching, invalid-text rejection, output completeness and process quiescence.

- Admit digest-bound public documentation reports as identifier-free informative
  context in source snapshots. Preserve the normative contract boundary and
  reject report obligations, changed bytes and paths outside the allowed docs.

- Seal already authorized support-source repairs through the bound workflow
  coordinator between executions. Bind local installed provenance, accepted
  authority, exact source and review evidence; preserve product state and
  recover interrupted commits without reusing root-turn grants.

- Preserve mixed JSON definition catalogs through explicit object-key and row-field
  selectors, including namespaced integer evaluation IDs. Reject empty or partial
  collections, malformed selectors, duplicate JSON members and identity collisions.

- Admit locally scoped JSON catalog IDs through explicit disjoint pointer scopes
  and namespaces. Preserve original IDs and normative authority; reject omitted,
  overlapping or duplicate definitions and keep exact source/program coverage.

- Load the session-handoff source reader explicitly in standalone owner commands;
  verify prepare, arm, binding and continuation in independent CLI processes.

- Add explicitly authorized SDLC coordinator renewal at clean checkpoints between
  executions. Preserve run, source, objective, lease and evidence identities;
  release the predecessor before one native fresh-session launch, bind the
  observed successor and reject duplicate or stale continuation. Retain ambiguous
  launch evidence and atomically publish immutable handoff receipts. Document
  host-specific new/resume/fork/compaction behavior and native proof boundaries.

- Support a root Python scaffold with exclusively owned, disjoint nested
  components; reject duplicate and overlapping materialization roots. Constrain
  Python source/wheel artifacts and verify separate locks and environments with
  real combined-project builds.
- Correct empty frontend environment rendering, keep TypeScript build metadata
  in ignored component storage, and align starter formatting with Prettier.

- Add explicit native Codex/Claude source scenarios to test-software-in-container:
  external models, credential-isolating streaming relay, enforced request/output
  budgets, frozen independent verification and neutral v2 evidence. Add provider-
  neutral model/API flags, fixtures and negative controls; ordinary suites remain
  the default. Native qualification is scoped to observed configurations.
  Reject media/stored-input protocol bypasses and absolute-path or combined-option
  inline setup commands; preserve native reasoning and client-tool continuations.

- Extend source-first skill repair with required-gap classification, preserved
  checkpoints, installation/activation checks and concurrent rollback refusal.
  Add isolated executable repair fixtures and deterministic controls for Codex
  and Claude, and align skill review/eval templates with separate evidence stages.
  Retain execution evidence after verifier failure, keep reports outside the
  enclosing repository, and distinguish protocol coverage from full qualification.
  Recognize correlated successful Claude Bash skill reads, and initialize Codex
  bundled skills offline before measuring fixture preservation.
  Keep fixture requests case-specific so unrelated fault descriptions cannot
  invite changes rejected by the preservation oracle.

- Honor an explicit request for a new publication branch from the remote default
  while starting on another feature branch. Freeze its starting commit through
  canonical PR intake and retain clean-checkout, new-name and prior-history checks.

- Align project-instruction symlink tests with the spec owner's earlier policy
  rejection and retain direct coverage of discovery's independent no-follow guard.
- Add GitHub LOC Modifications reporting with `--loc-modifications-report`,
  organization/user-owned repository selection through `--owner`, and optional
  `--top K`. Aggregate merged-PR additions plus deletions into one column;
  preserve visible-scope, whole-PR attribution, ties and partial-evidence limits.
  Keep normal activity reporting and shared backlog behavior unchanged.

- Fix host-memory checks in Linux systemd login scopes by requiring native
  non-container evidence instead of treating every non-root cgroup as a container.
  Container and unavailable-observation cases continue to block heavy work.
- Fix design extraction review findings: enforce the artifact byte cap during
  ingestion and declare required sibling skills for publication evals. Missing
  eval prerequisites yield `UNAVAILABLE` before native runs; publication assertions
  remain intact.
- Align extraction review and progress checks: preserve omitted counters, require
  precise finding locators and a planning finding for an omitted roadmap, and
  accept requirement coverage across the union of mapped features.
- Add unattended `design --extract-once SOURCE [--project-root TARGET]` for a
  researched, source-traceable documentation baseline and consolidated gap report.
  Require item-level research coverage and measured progress for every design.
- Extend canonical paired publication to explicit filesystem targets without Git
  setup; preserve Git workflow guards, stable identities, CAS and rollback.
- Share pure roadmap checks and add deterministic extraction, publication and
  docs-only evaluation boundaries, including unreadable-source and target-drift cases.
- Omit the Codex-only `additionalContextLimit` field from managed Claude hook
  projections so scoped skill updates preserve existing Claude registrations.

- Separate GitHub issue assessment status from type and optional finding.
  Green `reviewed` means assessed without design or delivery commitment; keep
  red `bug`, new-capability `feature-request`, and existing-capability
  `enhancement`. Use plain finding labels including `already-fixed` and
  `needs-information`; require explicit maintainer policy for deferral/rejection.
  Preserve whole-issue evidence, independent planning/closure authority and
  unrelated PR/automation labels. Catalog cleanup remains separately requested
  maintenance, with no legacy aliases or automatic global label deletion.

- Fix six design/troubleshooting review findings: align standard-depth routing,
  withhold unsafe truncated stream tails, redact nested evidence keys without
  dropping collisions, and return incomplete collector exit codes. Bind diagnostic
  v2 reviews to frozen execution conditions and trial identities, reject invalid
  isolation/resource settings, and deny same-owner reads of the synthetic canary.
  These source regressions do not establish native qualification or activation.

- Align design and troubleshooting evaluation guidance with the shared runner's
  frozen sibling catalogs and ordered tool evidence. Correct design case counts
  and preserve separate native-mode, transient-write and live-provider proof limits.
  Bind executed cases to frozen definitions, reject compound-command reference-read
  claims and run design preservation checks in the existing skills CI job.

- Consolidate duplicated `design` phase detail and add provisional, evidence-based
  decision approaches to `design` and `troubleshoot`. Combine pattern-fit checks,
  discriminating observations and bounded search while preserving planning and
  repair authority, existing phases, causal proof, budgets, reporting, specialist
  ownership, and README/portable-HTML behavior. Add preservation maps and behavioral
  cases; performance remains unqualified until matched native comparisons pass.
- Extend the shared native evaluator with model selection, alternating repeated
  pairs, frozen sibling catalogs and complete package fingerprints. Retain bounded
  redacted tool evidence, separate agent/judge metrics and blinded assertions, fail
  incomplete traces explicitly, and verify read-only workspace changes independently.
  Share the existing tree-accounting reducer with diagnostics without weakening its
  incomplete-Codex-lineage gate; no managed installations are implied by static checks.

- Allow explicitly requested `being-fixed` progress labeling for repairs already
  authorized and underway. Define scoped creation, additive updates, independent
  readback and owner-controlled removal; review and planning alone never start
  implementation or prove resolution.

- Allow implicit `github-issues` selection for concrete issue assessment,
  triage, planning and closure requests. Align the description, invocation
  policy, Claude frontmatter and trigger evals with the existing Codex policy;
  preserve the validator's contract checks. Natural-language selection grants
  no unrequested comments, labels, plans, closure or implementation authority.

- Rename `review-github-issues` to `github-issues` without an alias. Select one
  action with `--action review|create-plan|close` (review default); replace
  `--label` with comma-separated AND `--filter` labels. Filter all matching open
  issues unless `--issue-batch` explicitly caps selection, and intersect labels
  with issue numbers/project scope. Close only freshly justified whole issues,
  with verified explanations, accurate reasons/duplicate targets and independent
  readback. Preserve file-only plans and read-only PR advisers; migrate managed
  installations without retaining the old skill or standalone action flags.

- Make `github-issues` review research and classify one product by default,
  applying type/outcome labels and evidenced related groups with concise review
  comments. Permit scoped missing labels, preserve state in review/planning, and require
  explicit `--project .` for whole-repository scope at multi-product roots.
  Gate design, shared batch plans, overviews and separate implementation offers
  behind `--action create-plan`; preserve independent review results on planning failure.
  Align fixtures with explicit whole-repository scope and separate type/outcome
  labels; cover relationship creation retries and repository/owner boundaries.

- Add explicit local-promoted document slice completion backed by immutable
  owner admission and Git evidence. Require every program slice and phase exit
  before aggregation. Extend the three-tier verifier with frozen supplied/derived
  source scenarios, revision/slice-scoped observations and native continuation
  and accepted-plan-change evidence; keep final application acceptance intact.
  Pin native activation parsing to the verified Codex 0.170.0 event contract.
  Preserve seeded document directories in readiness fixtures and isolate
  phase-observer mocks and nested fixture cleanup across real-Git tests.
  Retain phase-specific read-only targeting when rechecking unsealed history.
  Preserve bounded exception types and source locations for deterministic
  failures without retaining messages or local values; restore nested execution
  fixture patches between cases.
  Admit valid intake-owned input declarations during initial phase publication,
  preserving their immutable history and rejecting altered or orphaned records.
  Reject malformed claim types through the input owner without traceback output.

- Define supplied-phase preservation and outcome-based phase derivation for
  large document-driven SDLC programs. Freeze reviewed planning provenance in
  source-bundle-v2 and reject program phase drift on admission and revalidation.
  Keep detailed planning bounded to upcoming slices and source interpretation
  explicitly reviewed. Add required supplied/derived multi-slice regressions;
  retain native planning and remote delivery qualification as separate evidence.

- Add explicit-only `withdraw-release --release` for GitHub releases, with
  resumable mutable asset removal and immutable metadata-only withdrawal.
  Preserve notes and tags, verify latest exclusion and download outcomes, and
  reject withdrawn releases in publication verification and observation.
  Reject ambiguous workflow metadata during version selection and preserve
  pending deletion identity across delayed responses and retries.

- Add explicit-only `create-branch` with optional `--branch`, collision-checked
  generated names and safe switching from the freshly fetched origin default.
  Preserve previous feature history, local work, hooks and worktree ownership;
  verify exact final refs and report partial failures without automatic rollback.
  Support a missing local default with narrow origin tracking; preserve existing
  mappings and reject default exclusions or conflicting tracking destinations.

- Default `github-issues` to the current folder's owning project; add
  explicit `--project` root/name override and `.` for whole-repository scope.
  Replace `--issue` with canonical `--issues`, filter before explicit batch limits,
  and retain evidence-based primary/shared ownership. Clarify that selected
  closed issues are assessed without reopening.
- With `github-issues --action create-plan`, save project overviews with exact
  batch fingerprints and offer operator approval. Explicit `$implement` uses
  existing per-batch runs; natural approval
  uses ordinary local implementation. Verify actual checkout/project targets,
  scoped paths and current evidence; preserve file-only detailed plans and
  separate publication/closure authority.

- Add an always-on source-first repair rule for encountered skill, hook and
  helper defects, including small tasks and non-blocking failures. Keep the
  shared procedure in global-context-management, align both native policy
  templates and validators, and preserve activation and authorization boundaries.

- Route protected merge completion by the broker workflow path, so descriptive
  run titles do not suppress exact-result CI recovery.

- Load repository-scoped merge operator IDs during local release qualification,
  preserving broker evidence validation and restoring the caller's environment.

- Continue authorized tasks after repairing repository-owned skill defects:
  update canonical source, validate, install through the existing script and
  resume while preserving checkpoints, deadlines and security boundaries.

- Reconcile an explicitly reviewed follow-up fix PR before release tagging,
  preserving original merge evidence and deadlines while requiring fresh ownership,
  protected merge and exact-result qualification.

- Use the canonical GitHub repository metadata endpoint in publication helpers,
  fixing release qualification failures caused by a trailing-slash HTTP 404.

- Discard failed GNU/BSD `stat` probe output during agent authentication setup,
  preserving ownership and permission checks on Linux and macOS.

- Share fork branch-access assessment between review preflight and publication.
  Recognize direct writes or upstream maintainer edits, distinguish denied from
  unknown evidence, preserve repository-token scope, and block only needed
  repairs. Report status-write effects separately and preserve private review
  isolation, existing publication ownership and read-only modes.

- Complete independently resolved directly closing-linked issues during explicit
  review-and-close requests, including superseded PRs whose fixes are already
  merged elsewhere. Preserve issue exclusions, plain-review limits, human
  reopening, current-default proof and verified per-effect recovery/reporting.

- Add explicit `review-pr --pr <number-or-URL-or-branch>` selection. Ignore
  valid label/batch options with a notice while routing by actual PR labels and
  state; retain authorized status updates and independent issue completion.
  Reject malformed syntax and ambiguous targets without fallback or batch work.
- Add opt-in exact-label PR and issue batches with a default total of five,
  frozen selections and no automatic continuation. Preserve existing defaults,
  per-item budgets, private review execution and lifecycle authority.
- Allow justified existing issue-label changes and independently reconcile
  linked issue labels, comments and closure. Verify merged replacement coverage
  before closing adopted PRs; preserve unrelated labels and human reopening.
- Collect shared linked-issue scope before per-PR handoffs and prevent terminal
  audits from entering enrolled automation's repair/merge processing path.

- Separate CI status observation from protected merge and targeted completion;
  retain strict review, required CI, recovery and disabled AI automation.
- Reuse exact-commit release qualification, use eight-hour release phases, and
  make ordinary post-merge result waiting and optional live UAT explicit.
- Preserve original image digests and Helm package bytes before publication
  effects so interrupted releases resume without replacing immutable content.
- Retain rerun source association without trusting historical success, reject
  unresolved result producers and deleted publication receipts, and preserve
  attempt-bound evidence for every image or chart recovery effect.

- Recover a release checkpoint after a maintainer merges its canonical repaired
  PR, preserving original execution evidence, identity and deadlines while
  requiring selected release-profile qualification before tagging.

- Refresh the exact verified upstream tracking ref after commit-push URL
  publication on Git versions that do not do so automatically. Preserve
  divergent or concurrently changed tracking history.

- Keep commit contract checks aligned with the Implement loop reference that
  owns source-drift retention guidance; verify both preservation and retained
  integration evidence.

- Remove the execution owner's remaining Git timeout. Long commit hooks use
  observed execution, bounded complete output and descendant cleanup before
  result parsing or recovery; seal-message bytes remain exact.

- Bound both browser runners' diagnostic storage with incremental stream hashes
  and byte counts, retaining separate assertion and trace artifacts.
- Bind worker health observations to monotonic clocks, assignment and native
  identity; incomparable ages remain unknown. New task records use v4.
- Attribute observed tools and lock acquisition waits through batched timing-v2
  counters with clock provenance, explicit unknown samples and inclusive totals.

- Reserve Implement verifier statistics PASS for canonical semantic admission.
  Reject premature generic stage writes before mutation so independent report
  inspection cannot create conflicting immutable lifecycle details.
- Declare explicit placeholder credential values for offline mocks in both
  disposable workflow objectives and their affected assignments. Preserve
  runtime credential handling, sensitive-content guards and failed attempts.
- Correct shared review guidance for whitespace checks on untracked files.
  Use file linters or a separate disposable Git copy, preserve the reviewed
  index, and retain unexpected failures under the caller's recovery rules.
- Freeze bytecode-free Python validation in the Implement test companion and
  clarify one-active-worker concurrency during authorized recovery. Preserve
  exact write claims, failure history and repair budgets.
- Replace elapsed-only worker, campaign, build and test stops in Implement and
  SDLC with health observations. Preserve explicit cancellation, scope and memory
  safety, confirmed-failure repair budgets, and exact cleanup ownership. Stream
  native output with bounded memory and reject incomplete acceptance protocols.
- Retain validation and final-delivery evaluator ownership when output or cleanup
  is unproven. Run delivery checks outside coordinator locks and revalidate
  authority, candidate and acceptance evidence before publishing a receipt.
- Share typed private Worktree dispatch between CLI and workflow callers, batch
  protected Git configuration observations, and retain fresh checks at effect
  boundaries. Record attributed operation timings without persistent caches.
- Collect exact verifier test IDs before execution, allow at most two audited
  independent groups, keep other groups exclusive, and stop queued admission
  after required failure. Preserve partial outcomes and bind inventory/timing
  evidence to parent reports and Implement preflight receipts. Retain collected
  test identities even when fixture setup changes test-object attributes.

- Admit SDLC worker runtime verification during an active counted validation
  recovery through the shared recovery owner's read-only proof. Bind the blocked
  receipt, dispatch, exact fresh worker and prior termination; retain scope and
  exclusive lease checks, and reject ordinary validation or stale repair state.

- Qualify the installed Implement workflow on Codex with 17 deterministic
  checks and all 19 live stages, including fresh continuations, native slot
  refill, application/browser persistence, semantic admission and exact cleanup.
  Preserve earlier failures and keep functional qualification separate from
  controlled performance comparisons and SDLC native qualification.

- Align Implement's native refill evaluator with admission, the actual slot
  release boundary. Preserve native departure and continuous peer evidence;
  support a recovered peer established before release and reject ambiguous
  same-snapshot replacement ordering. Retain earlier failed trial outcomes.

- Clarify that explicit Implement continuation must bind the fresh session
  through intake, including after delivery. Order the live fixture's database,
  API and frontend tasks to exercise genuine slot refill and declare initially
  absent tier paths; preserve strict overlap, recovery and continuation checks.

- Align Implement setup ordering: configure requested worker, wave-task and
  retained-worktree ceilings before the first integration allocation. Make the
  live fixture's two-worker setup explicit and preserve frozen-policy guards.

- Align Implement's semantic verifier with final specification fulfillment and
  authorized worker recovery. Verify receipt-bound classification changes,
  immutable execution contracts, preserved failure/termination evidence and
  fresh session histories; reject missing, altered or reused proof.

- Align Implement's live fixture assignments with native private file modes:
  require image-local runtime access to copied code, configuration and static
  assets, with offline checks and independent live acceptance. Preserve the
  private native umask, host permissions and nonroot execution.

- Fix shared workflow sensitive-content screening for dynamic keyword-argument
  lookups ending in one comma. Preserve literal and ambiguous-expression guards,
  with a real Git commit-admission regression for the native failure.

- Reduce Implement/SDLC coordinator overhead with indexed history projection,
  coherent per-observation source reuse, one aggregation observation and one
  hook decision-state discovery. Preserve checks across Git effects and input
  archival. Bound readiness traversal separately from its 256-file allowance.
  Derive blocked-worker failure bindings through the repair owner and reject
  stale recording, recapture and dispatch before budget effects. Preserve
  immutable replay, native ownership, recovery limits and cleanup.
  Use a shared invariant reference with conditional detailed reads, separate
  UAT input/read sections, and retain verifier scenarios in required references.
  Add regression, dependency-closure and repeatable paired performance checks;
  local evidence remains separate from native and model-quality qualification.
  Keep verifier quality cases external to product SDLC phases and document the
  benchmark exclusion specifically for execution-basis identities.
  Include readiness integration regressions in Implement verification before
  live preparation, retaining the existing per-suite timeout.

- Make UAT optional for Implement and Agentic SDLC. Requested campaigns wait for
  meaningful ready scope; missing optional prerequisites leave a retained handoff
  without blocking implementation or eligible PR/merge. Separate implementation
  admission from executed UAT evidence, preserve defects and cleanup obligations,
  and cut over frozen/local/remote schemas together without compatibility shims.
  Keep container and Nebius campaigns explicit-only; existing environments use
  project harnesses directly. Installation and live qualification remain separate.
  Select the combined promoted UAT candidate independently of execution-ID order,
  include phase-only acceptance in whole-objective coverage, and freeze the
  container owner for explicitly requested three-tier workflow verification.
  Share campaign criteria with late-testing handoffs and retain criterion
  identities in UAT events so changed requirements cannot silently clear defects.

- Allow automatic Implement/SDLC admission for clean projects while unrelated
  sibling folders are dirty, using complete committed input declarations and
  immutable per-execution dependency history. Protect shared inputs and preserve
  full-clean manual creation and final promotion. Return evidence-backed delivery
  messages with the owning continuation command, including post-promotion recovery.
  Document the original/outer/integration/task hierarchy and distinct lifetimes in
  the portable workflow guide.
  Reject dependencies nested under dirty shared submodules, whose status is
  reported at the parent gitlink, including dirt hidden by local Git display
  settings, without broadening write ownership.
  Fail explicitly for declared reads across gitlinks whose contents are outside
  the committed execution snapshot, including ignored nested inputs.

- Strengthen Implement verification with frozen preflight/catalog binding,
  lifecycle-owned Playwright evidence, native failure precedence, and separate
  root ownership versus active-generation schema validation.

- Extend shared statistics to Implement: capture initial architecture before
  specification bootstrap, report accepted-objective scope and actual owner phases,
  and distinguish running workers from reserved slots in read-only status. Include
  aggregation/cleanup receipts and preserve sanitized reports through verifier
  cleanup. Reuse freshly verified bases only within protected transitions and skip
  heartbeat-only reporting scans, retaining history integrity and safety limits.
  Performance and fresh native qualification require separate measured evidence.

- Factual SDLC architecture and execution statistics with immutable initial and
  terminal reports, preserved launch/worker history, measured overlap and explicit
  gaps. Existing status uses the same read-only projection; no ETA or acceptance
  authority is added. Buffer passing deterministic test output so automatic
  summaries preserve named outcomes while failed-test diagnostics remain visible.
  Combine declared and observed feature references per component, and recheck
  statistics evidence when admitting canonical live results.
  Load the statistics command's trusted runtime directly and test initial
  inventory capture in an isolated process without preloaded workflow modules.
  Observe canonical worker-result receipts, distinguish reserved slots from
  running work, and summarize retired accepted results without double counting
  replacement tasks. Report counted repair dispatches independently of worker
  recovery operations. Refresh resolved planning gaps and clarify that recovery
  events bind the complete current fingerprint mapping, including context.
  Use the execution owner's canonical task fingerprint before preparation too;
  unchanged locked tasks no longer appear as scope changes when prepared.
  Derive peak observed workers from coherent owner states independently of clock
  compatibility. Zero-duration samples no longer turn incomplete timing totals
  into zero; fully measured zero-length attempts retain their measured values.

- Prefer OpenAI Agents SDK for general agentic workloads in `ai-stack` unless
  explicitly overridden or an accepted fixed stack applies. Keep direct calls
  simple, qualify non-OpenAI routes, and block failed gates without silent
  framework substitution. Align SDK state, approval, tracing and upgrade guidance.
- Extend `ai-agent-design` with resource-pressure safety, bounded lifetime
  delegation, disjoint child budgets, helper-operation settlement, cleanup after
  expiry, purpose-scoped authority and restore barriers for revoked context.
  Preserve provider-neutral design and separate source checks from live proof.

- Separate owner-proven pre-effect input correction from feature repair: two
  submissions in 300 active seconds, preserved feedback and unchanged repair limits.
  Preserve ordinary pre-phase publication and immutable result replay across
  coordinator succession without granting a new correction exemption.
  Cover missing record terminators and literal HTTP route formatting, bind
  completed-phase handoffs to their recorded next owner, and preserve classified
  failure accounting. Native verifier children create private result files with
  a child-only `077` mask; historical permission failures remain failed.
  Deterministic feature selection appends a matching coordinator checkpoint
  while preserving its original startup observation.
  Checkpoint reviewed canonical authoring before fresh candidate validation,
  preserving wave receipts and counted repair limits. Allow bounded browser
  re-evaluation only for a distinct candidate at its current repair gate; retain
  every attempt and keep failed browser trials terminal. Preserve virtualenv
  interpreter invocation paths while hashing validation executable bytes.
- Require convergent coordinator steering readiness before planning, preparation
  and new worker admission; expose canonical read-only candidate/result checks.
  Return the authorized run's selected project as the readiness command's working
  directory, preserving owned Git scope enforcement before and after planning.
  Exclude known owner metadata clocks in JSON and Markdown while retaining
  substantive dates, nested schema fields and unknown record content.
- Make diagnostic time accounting atomic and replay-safe, share native capacity
  with bounded diagnostic sidecars, and retain serial fallback without effective
  tool restrictions. Report inclusive workflow timing and idle reasons without
  inferring performance improvement or native qualification.

- Observe an integrated-wave repair while a counted child suspends its parent.
  Validate the exact immutable lineage, commit, obligations and budgets through
  a read-only repair-owner query. Preserve active mutation authority, clean target
  and quiescence guards; reject unrelated, tampered or terminal repair history.

- Release exact stopped worker slots during typed design/test revision. Archive
  superseded candidate bytes, staging state and Git history before replacement
  admission; verify ownership and archive readback before retiring checkouts and
  releasing physical capacity. Preserve failed evidence, support interrupted
  retirement, and verify archives again before promotion.

- Align PR and issue workflows through one lifecycle contract: meaningful
  contribution assessment, verified status labels, causal live-test repair,
  one attributed replacement with inherited budgets, and independent issue
  closure with a verified fallback after merge. Preserve plain-review and SDLC
  limits, human reopening, unresolved issues and protected merge gates.

- Archive terminal verifier process registrations after complete owned cleanup
  and proven native absence, then retire the unchanged active ledger. Preserve
  immutable history and interrupted-retirement replay without increasing the
  64-invocation trial limit or weakening active-process and ownership guards.

- Let authorized agent authentication setup use the configured active human
  profile when runtime selection points to an agent profile. Preserve explicit
  human overrides, bounded authentication, active-profile restoration and
  rejection before IAM when no selected human session is available.

- Preserve counted repairs interrupted by independent failures in v3 repair
  control. Restore the exact pending parent after verified intervening completion
  only when all obligations are covered; retain budgets, child evidence and
  ordered revalidation. Reject stale state without conversion, guard replay and
  interrupted publication, and require real-Git corrective-wave coverage.
  Persist consumed time and exhausted status when intervening completion reaches
  its time limit, so retrying cannot restore authority or reset the budget.
  Preserve canonical completion journal entries and let recovery observers read
  owner-validated completed-child records without changing active authority.

- Admit read-only classifier observation after native integrated-wave failure.
  Validate exact failed-wave authority, counted dispatch, frozen validation and
  writer/lease quiescence at the clean `repair_required` boundary; retain runtime
  rejection and add required real-Git observation and tamper regressions.

- Enforce classified, counted SDLC blocked-worker recovery at both authorization
  and ownership transfer. Bind the exact result receipt and current target in
  v2 authorizations; reject stale, completed and unclassified authority without
  changing ordinary Implement or interruption recovery. Preserve repair counters
  and revision routes, and discover optional instruction files before reading.

- Make TDD checkpoint fields explicit: output labels use `current_phase` while
  the active run retains `status: running`. Keep current state and immutable
  checkpoints consistent, distinguish already-green test evidence, and preserve
  uncommitted initial tests and existing runtime cleanliness guards.

- Observe corrective TDD after a completed reviewed replan while execution remains
  `repair_required`. Reuse exact failure, review and quiescence proofs; require the
  clean failed commit and existing sealed tests, preserve runtime rejection, and
  register real-Git observation and tamper regressions as required capabilities.

- Clarify native worker capability checks before arming: explicit command cwd
  and verified inherited support-directory grants can satisfy the admitted
  envelope without spawn setters. Include the assigned startup/heartbeat cwd
  in worker prompts, separate from frozen validation cwd; preserve permissions,
  failure evidence and existing requeue/recovery ownership.

- Include each worker's exact executable task checks and Git-root working
  directory in its native launch prompt. Read only its immutable basis and
  digest-bound validation plan; reject missing, changed or unsafe evidence
  before launch. Preserve independent acceptance and existing failure handling.

- Clarify the live SDLC verifier's companion launch request: use available native
  agent tools for a single worker, with the admitted envelope and unchanged
  permissions. Keep sequential CLI dispatch a supported-host fallback and retain
  launch failures without automatic retry.

- Observe owner-completed corrective preparation without advancing repair state,
  and admit pending test-revision TDD observations before sealing. Require exact
  authority, review, quiescence and scope proofs while preserving runtime gates;
  register both recovery observation paths as required verifier capabilities.

- Recover proven integrated plan-command defects through counted, reviewed
  validation revisions and corrective waves before untouched future tasks.
  Preserve failed receipts and immutable task checks; permit independently
  validated no-change corrections without cosmetic commits. Terminal cancellation
  retains quiescent unresolved integration without rewriting wave history.
  Register its real-Git cases in the execution suite and check actual unittest
  collection against every declared execution capability.
- Align enrolled automation templates with repository controls
  `AI_AUTOMATION_PR_REVIEW` and `AI_AUTOMATION_RELEASE_PUBLISH`; preserve
  default-off behavior and independent fork merge eligibility.
- Preserve owned verifier contexts when source or design changes, and stop before
  expensive regression suites when prerequisite checks fail. Add bounded original
  context restoration with recorded-hash proof, unchanged fixture ownership,
  immutable recovery evidence and interruption replay before aggregate cleanup.
- Add guarded late TDD repair for classified active-task test defects. Reuse
  typed revision ownership to retain failed workers, seal exact reviewed test
  files, preserve original TDD and independent acceptance, and require fresh
  corrective assignments and downstream validation.
- Restore declared outer host-memory ownership for sandboxed SDLC container
  acceptance while preserving client supervision and exact container cleanup.
  Report failed container launches before attempting to retrieve missing receipts,
  and retain structured evidence from completed failing tests.
  Normalize exported source-directory and inventory permissions for nonroot
  containers while preserving private host temporary parents and native umasks.
- Restore canonical owner identities in worker-dispatch test fixtures and cover
  owner-specific SDLC task-acceptance instructions; align the documented v5 lease
  and verifier self-test expectations with the 19-suite catalog.
- Add frozen SDLC task acceptance policies, owner-supervised command/container
  trials, source-bound receipts and deferred-evidence gates. Retain combined-wave
  checks and final integrated UAT; leave Implement behavior unchanged. Extend
  the live verifier with early isolated trials and final debt reconciliation.
- Bound container receipt streams before host storage and include SDLC-specific
  dependencies when freezing the live verifier catalog.
- Preserve deferred debt from undispatched historical plans and reject acceptance
  policy changes during same-plan refreshes.
- Verify preserved task acceptance when observing original TDD across additive
  corrective plans, alongside existing executable-validation and source lineage.

- Bind enrolled automation candidate CI and merge attestations to explicit request/source identities; honor default-off fork merge eligibility and avoid backlog status recovery.

- Make publish-release the sole supported maintainer GitHub Release entry point. Keep enrolled publication in the shared Actions backend, prohibit regenerating project-local publishers, and consolidate release-dispatch regressions in its test lane. Limit standalone release-template setup to non-enrolled repositories.

- Harden Nebius live-test recovery: atomically journal complete operation
  descriptors, preserve sanitized cxcli failure evidence, use canonical native
  home resolution, reject recovery overrides and require source identity.
  Cover guest-evidence acceptance and rejection with offline tests.

- Add `test-live-on-nebius` with implicit discovery, scenario-driven cxcli/SDK
  provisioning, protected recovery journals, human-console quota requests and
  scoped cleanup. Allow exact-target auth delegation and persist SDK operation
  receipts before waiting.

- Automate per-objective project worktrees for Implement and Agentic SDLC on
  eligible feature branches. Share logical project claims, native-home capacity,
  worker slots and wave fairness; continue and inspect status from original
  folders. Validate combined aggregate candidates before promotion, retain failed
  evidence for fresh corrective execution, and verify cleanup through durable
  delivery receipts. Protect publication with the shared source reservation.
  Reconcile cancelled unleased intake after exact owner cleanup without letting
  historical outer metadata hold an empty admission slot. Preserve unfinished
  execution and lease ownership.
  Keep inner and aggregate gate reviews and executed qualifications distinct;
  retain later failed observations and failure provenance across stages.
  Validate execution bases and validation plans with their producer's canonical
  digest, with a real-producer regression covering current and historical reads.
- Add an offline portable HTML architecture presentation and two-project start
  examples. Align live verifiers with concurrent sibling projects, preserving
  inner application UAT separately from final aggregate acceptance. New private
  schemas reject unsupported old state without migration.
  Require typed shared-capacity evidence for all three home limits, including
  retained task worktrees while objectives wait, in both live verifiers.
  Retain bounded native launch metadata for prestart failure diagnosis without
  retaining prompts, commands or output. Bind public native adapter environments
  to the selected project even when the verifier starts outside the fixture.
  Match browser failure owners as complete tokens so continuation failures keep
  their actual workflow-owner recovery advice.
  Preserve unbound initial specification receipts when only a sibling project
  has a publication owner; retain explicit identities and registered-owner
  guards. Cover the paired publisher and real SDLC preparation across projects.
  Observe worker startup through the installed owner's immutable liveness
  deadline instead of a stale verifier-only timeout. Clarify that the live
  SDLC fixture uses a normal project-owned bridge for loopback web publication,
  with no published database port.
  Require explicit outer-verifier host-memory monitoring for sandboxed native
  trials and propagate that setup ownership to worker assignments. Preserve
  immediate command results before handling optional session IDs, and verify
  recorded task/workspace ownership before stopping a monitor.

- Refactored `troubleshoot` into seven evidence-driven phases with provisional
  routing, explicit scoped exclusions and conditional bounded read-only native
  investigators. Preserved public budgets, helper schema 2, `diagnosis-v3`, report
  classes, provider gates and Stop ownership.
- Standardized technology decision guides, added AMD/provider routing, and expanded
  process/quality cases. Diagnostic accounting now separates aggregate actions,
  inclusive/disjoint usage and coordination overhead, with fail-closed completeness
  and accuracy/action/latency/token qualification gates. Native speed and quality
  improvements remain unqualified until isolated paired trials pass.

- Add public, product-neutral `test-software-in-container`, broadening and renaming
  the initial software-upgrade-test draft. Bare invocation tests the current
  project source with automatic compatible suite selection; installation and
  installed-image tests are explicit. Support independent upgrades, patches and
  state migrations with verified baselines and scoped evidence. Add static suite
  discovery, a full flag/default README, v2 inventory/result contracts, source
  fingerprints covering directory modes and symlinks, and an optional observational
  pytest reporter. Require per-suite test accounting and harness-observed process
  completion; preserve skipped, missing, interrupted and failed evidence. Keep
  source campaigns separate from lifecycle tests, reject old aliases/schemas and
  retain historical reports. Extend neutral examples, evals and focused CI checks.
  Preserve observed POSIX signal return codes when classifying interrupted suites,
  retain earlier assertion failures, and clarify namespaced reporter staging.

- Align SDLC verifier fixtures with current worker results and explicit coordinator
  identity. Extract bounded suite execution and capability reporting, including a
  measured dispatch timeout, progress and interruption evidence. Add aggregate
  ownership-checked lightweight/live cleanup with resumable checkpoints and report
  retention and Git observations that preserve the sealed index. Separate source startup discovery from native hook correlation and
  require both for three-tier qualification; preserve unsupported prior evidence.
  Select the native coordinator explicitly for outer startup observation, match
  actual command-execution events, and admit incomplete-startup cleanup only
  through independently validated product ownership and quiescence.
  Pin the v8 live lifecycle to its physical installed catalog and runtime closure;
  reject source-catalog native launch and delegate aggregate semantic validation
  to a fresh installed-owner process without weakening exact execution bases.
  Admit read-only classifier observation of supported pending design revisions
  through Worktree validation of active authority, immutable preparation and
  retained quiescent writers. Preserve coordinator-only mutation and runtime
  rejection; require fresh phase evidence after material design replanning.
  Attribute browser recovery advice to the recorded owner instead of mentions of
  unrun acceptance. Document native cancellation and exact worker reconciliation
  before teardown of failed runs with retained scheduler slots.
  Normalize cleanup drain timeouts to structured unproven results and still
  verify process-group absence. Freeze the loader-defined native hook closure,
  reject changed or missing helpers and count unterminated file bytes while
  preserving native receipt fields. Align installed-owner examples and aggregate
  terminal cleanup instructions.
  Reuse the lifecycle test module's canonical import so combined fixture suites
  keep the same owner instance for cleanup assertions.

- Recheck ready Worktree candidate registration and attached branch before source
  promotion. Complete final process-group signaling when cancellation interrupts
  the grace period. Bind acceptance executable lookup to the target checkout and
  retain validator ownership through coordinator handoff and lifecycle cleanup.
  Add regressions for these boundaries and align lifecycle/schema references.

- Separate worker concurrency, wave size and retained worktree budgets (defaults
  4/8/16), with frozen run policy, fresh host/session capacity and whole-wave
  reservations. Admit independently verified no-change results without cosmetic
  commits and require producer-owned exact-target receipts for combined waves.
  Preserve historical evidence and peer heartbeats during acceptance checks.
- Persist public Worktree merge intent before Git effects, revalidate integrated
  replay proof, and retain ownership when removed paths reappear. Pin native
  process groups through descendant cleanup on successful and failed launches.
  Coordinate shared execution schemas and both coordinator/verifier consumers;
  old state is retained and rejected without compatibility shims.

- Align selector-format denial feedback with known-project reuse, separate local
  preparation and one corrected retry. Add semicolon/heredoc regression cases
  and a separate-call auth-scope control while retaining strict selector parsing.

- Add a shared host-memory observer and foreground supervisor. Warn and continue
  at <=4 GiB while above 2 GiB; stop owned work safely at <=2 GiB and notify the
  user. Align Codex/Claude personal policy templates, focused partial-home checks,
  full setup validators and cleanup tests. Preserve unrelated applications and
  native configuration; no new hook or persistent monitor is installed.

- Require separately recorded, freshly validated source-integration proof before
  managed SDLC run completion; keep proof recording and completion distinct.
  Use one execution-owned native Git message contract for seal creation,
  interrupted recovery and historical verification. Preserve full bodies,
  indentation, Unicode and comments under explicit whitespace cleanup. Retain
  commits and intent when hooks rewrite content instead of publishing a seal.
  Add real-worktree completion and commit-boundary interruption regressions.

- Observe documented TDD output checkpoints before their tests are sealed.
  Replace the private classifier-only flag with a named read-only phase purpose;
  retain clean deployment gates, exact target identity and historical receipts.
  Add real-Git regressions for output observation and rejected runtime access.
  Bind pre-seal receipts through the owner's exact seal transition and original
  wave base when validating later corrective-plan history.
  Compare full seal messages with Git whitespace cleanup, preserving their bodies.

- Permit unused global LFS configuration in private PR reviews without running
  LFS or changing caller configuration. Reject actual LFS-managed paths at
  checkout, repair and publication boundaries. Route release cleanliness and
  ancestry checks through the same guarded owner. Add read-only historical-task
  audit and evidence-bound, archived tombstone retirement; retain uncertain
  owners/effects and preserve shared session evidence. Keep v4 authority and
  defer full LFS support.

- Isolate standalone and nested PR reviews in canonical owner-bound private Git
  repositories. Preserve concurrent caller edits and local refs while publishing
  safe repairs to the existing PR. Add subordinate authority, ordered locks,
  resumable allocation/deletion and release execution-proof handoffs. Upgrade
  transaction schemas to v4; drain active older operations before installation.
  Fail closed on executable hooks/filters/drivers until restricted execution exists.
  Align parent pause/resume evaluations and schema-cutover guidance, register
  release consumer regressions in CI, and verify installed cross-owner handoffs.

- Make first SDLC phase initialization a tested coordinator-owned operation.
  Preserve hook audit telemetry, validate native and managed lease ownership,
  and recover interrupted initial publication without overwriting evidence or
  resetting later phases. Keep hooks, intake and verifier observers read-only
  at this transition.

- Include dated Participants additions and proven initial membership in
  `jira-report` for `--user` and default self. Discover field/account identities,
  preserve earlier additions after removal, and distinguish confirmed field
  absence from missing metadata/history without changing report columns.

- Align commit contract checks with Implement's documented dirty-source boundary,
  native termination, typed result ingestion and coordinator-owned commit receipt.
  Include the shared Git environment module in hook installation expectations.

- Carry accepted issue plans through optional typed Implement objective metadata,
  sealed per-issue validation and an immutable local-delivery receipt. Authorized
  PR work refreshes current-head evidence, verifies concise comments and renders
  fully qualified native closing references for resolved members only. Merge
  verification reports actual issue states separately from result CI. Preserve
  triage-only ownership, partial issues, human PR content and explicit authority;
  add no watcher, issue-write broker or publication/merge permission.

- Align GitHub issue batch review by validating every argument before discovery
  and refreshing shared member/source evidence before each acceptance. Cover
  sibling drift, frozen selection and reuse of a shared plan for one selected
  member without changing unselected issues or maintainer edits.

- Extend `review-github-issues` to review the full open backlog by default,
  with comma-separated `--repo`, `--issue` and ordered project `--priority`.
  Check every issue number in every selected repo and finish repos in input
  order. Group by project, prioritize remaining groups by issue count, and
  review shared remediation batches by severity then size. Save one verified
  file-only plan per accepted batch with individual issue acceptance criteria;
  preserve per-issue decisions, existing edits and partial-effect readback.
  Replace positional selectors without compatibility aliases.

- Admit the specific editor branch-history hint in sealed owned Git checkouts
  only when it names the frozen origin default. Preserve configuration bytes,
  reject other values and unsupported settings, and retain failed evidence
  through exact cleanup.

- Route missing native-environment evidence to its phase owner instead of
  inferring a Docker failure from the word environment. Preserve explicit
  inspection, Docker/Compose, inventory and browser investigation routes.

- Keep canonical spec templates and emitted metadata compatible with default
  Markdown line-length checks using marker-only next-line MD013 exceptions.
  Preserve prose validation, exact marker syntax, existing human-owned envelopes,
  line endings and paired-publication guards.

- Admit a complete validation diagnosis after a failed counted artifact repair
  through the existing owner route, preserving failures and repair ceilings.
  Version the private diagnosis contract to v3 across diagnostic, corrective-plan,
  Stop-hook and verifier consumers, including the plan template; reject retired
  active and referenced records before dispatch or completion writes, without migration.

- Validate preserved original TDD evidence across completed appended corrective
  waves using locked plans, owner replan records, unchanged completed tasks and
  the original seal. Keep current submissions and later acceptance bound to the
  current execution basis; reject missing, changed or ambiguous lineage.
  Lifecycle v7 rejects older active state without migrating historical reports.

- Permit read-only classifier phase observations on the exact unsealed integration
  checkout during native classification. Preserve runtime/acceptance cleanliness,
  worker isolation and Git identity checks without requiring an early commit.

- Align the shared Git reader with the three-tier lifecycle's existing 1 MiB
  state limit so retained diagnostics do not block native commands or cleanup.
  Keep small profile files bounded at 64 KiB and preserve size/integrity errors
  instead of misreporting them as malformed JSON.

- Wait for saved checkbox state after one completion action in three-tier browser
  acceptance. Support asynchronous confirmation and DOM replacement, preserve
  API/database checks, and reject unconfirmed or already-completed state. Freeze
  the shared helper and cover it with real headless control regressions.

- Add guarded prepared-design revision transitions for proven active-task design
  defects. Consume the existing counted repair authority, preserve terminated
  failed workers, seal only the semantic owner's canonical pair, recover the
  exact interrupted commit, and schedule fresh tasks after immutable history.

- Make three-tier runtime registration discover and inspect owned services from
  path-only route inputs. Retain immutable sanitized inventory diagnostics through
  cleanup; separate worker lease evidence from clean build-bound acceptance and
  require classifier-linked development recovery. Versioned state rejects old active
  state while preserving historical reports.

- Preserve SDLC repair obligations across successive failures with immutable
  cursor archives and inherited classification references. Restart combined
  revalidation under the new successful dispatch, and allow the final admitted
  repair to finish its gates without increasing the retry ceiling.

### Workflow and runtime changes

- Document the live verifier's existing Compose action list and worker teardown
  with `stop web db`; keep resource deletion with lifecycle cleanup. Expose the
  list in helper help and rejection errors. Require outer observations to retain
  named failing predicates and sanitized values before teardown changes state.

- Clarify SDLC first-start initialization after accepted registration and before
  checkpoint reads, startup observation or routing. Preserve reconciliation of
  existing and partial history; keep phase transitions with the bound coordinator.

- Bound live Codex project-config admission to the validated checkout root,
  including linked worktrees, instead of rejecting ordinary config above it.
  Require the exact `.git` root marker and reject bare-origin native launches.

- Normalize SDLC environment-failure invalidations to their existing canonical
  gate surface while preserving the original phase evidence. Keep unsupported
  phases blocked and retain inherited obligations across later classifications.

- Route proven environment failures during active SDLC implementation through
  the existing counted task-attempt and shared fresh-worker recovery path.
  Preserve failed evidence, stopped-writer and lease checks, assignment scope,
  downstream revalidation and later-stage recovery boundaries. Clarify native
  permission prerequisites in the common Implement/SDLC worker envelope.

- Require explicit recreation of both owned three-tier services at every
  startup, with detached health waiting and a separate web build. Preserve the
  database volume and reject ambiguous startup requests before Docker runs.
  Clarify that conditional troubleshooting produces diagnosis evidence rather
  than an extra canonical phase receipt.

- Clarify failure-record timestamp errors and input help to the existing
  whole-second UTC format, including the required `Z` suffix; keep validation
  behavior unchanged.

- Default `github-report` to all human contributors grouped by repository/user,
  with optional `--user TEXT` substring matching on login or public profile name.
  Keep one full shared open backlog independent of the user filter; preserve
  per-user roles and count shared GitHub items once in repository totals. Use
  a two-line User/Repository/Folder and Date header. Replace the internal output
  with schema v3, preserving verified issue credit, folder inference, partial
  evidence and read-only behavior without legacy aliases.

- Share an explicit stop-before-repair worker handoff across Implement and SDLC.
  Preserve unexpected failed checks and blocking review findings for coordinator
  classification before retry; expected negative feedback must be declared in
  advance. Clarify the 30-second heartbeat target and unchanged 240-second guard.

- Preserve the original null execution basis of an immutable classification
  receipt admitted before preparation. Historical validation checks admission
  order, objective, artifact integrity and ancestry; current receipts still
  require the current basis and invalid preparation remains an error.

- Give shared SDLC and Implement worker startup a canonical five-minute window,
  separate from the one-hour work limit. Prepare handoffs before arming and
  dispatch immediately; reject obsolete startup limits and preserve guards
  against prestart edits, scope violations and deadline renewal.

- Share observed loopback-binding validation across three-tier registration,
  deployment and restart, accepting IPv4 or IPv6 without an internal-port
  assumption while rejecting extra publications and mismatched literal hosts.
  Isolate project-spec validation fixtures from the ordinary agent home and
  bind promoted-checkout fixtures to their actual synthetic coordinator.

- Share assignment-derived worker launch contracts and immutable native-result
  receipts across Implement and SDLC, including sequential adapters. Completion
  consumes only a validated implemented receipt; blocked/replan results fence
  new dispatch while active peers drain. Preserve recovery evidence across
  coordinator succession and use one digest convention for recovery authority.
  Return resource-owner failures as structured CLI errors.

- Reject mismatched three-tier API paths and endpoint origins before runtime
  inventory updates or browser attempts. Bind independent API checks to the
  frozen `/api/v1/tasks` contract and report malformed URLs as controlled errors.

- Add an honest blocked outcome for native workers whose work or validation is
  incomplete without a material specification gap. Return validated evidence as
  `WORKER_BLOCKED`, stop later dispatch, and preserve coordinator-owned diagnosis
  and strict completion/admission checks.

- Preserve bounded, screened blocked/replan diagnostics when a sequential worker
  exits successfully before `task-start`. Keep `WORKER_FAILED` and a distinct
  diagnostic-only `prestart_result`; retain all liveness and admission guards.
  Malformed JSON, including oversized integer tokens, returns a fixed error.

- Admit native workers before spawning and supply the shared engine's required
  project-state and runtime-lease directories. Validate selected-home, run,
  project, assignment and coordinator identity before grants or storage setup.
  Both hosts retain existing sandbox, approval, locking and ownership controls.

- Preserve failed three-tier acceptance validation records against replacement,
  with idempotent identical replays. Clarify that repairable authoring and
  development checks retain phase evidence and counted repair history; an
  existing acceptance failure still requires a fresh trial.

- Document the exact three-tier phase-result input path in the live procedure
  and recorder help, and include it in path-rejection diagnostics. Preserve
  strict canonical-path admission and recorder-owned immutable archives.

- Preserve the exact worker-result rejection guard as a fixed diagnostic label
  so failure classification can distinguish invalid result conditions. Keep
  rejected content private, retain all admission rules, and return controlled
  failures for malformed status and spec-gap kinds.

- Check SDLC design candidate Markdown before paired publication and require
  descriptive source links. Preserve project settings for private candidates,
  existing template exceptions, shared publication and counted failure routing.
  A private checker exempts only canonical machine-marker line length in memory,
  retains prose and citation checks, and reports original lines without source
  excerpts or candidate edits.

- Recognize bounded CSRF lookup expressions in SDLC hook and worker-evidence
  secret screening, including a trailing JavaScript semicolon. Preserve literal,
  ambiguous-input and provider-specific guards, and prevent unrelated placeholder
  text from suppressing a credential match.

- Bind live failure-classification receipts to their actual pre- or
  post-preparation context, retaining strict execution-basis and integration
  checkout checks during prepared execution. A selected feature or locked plan
  alone no longer implies preparation; partial execution evidence and missing
  previously observed execution remain errors.

- Use a provider-supported worker output schema so native workers can start.
  Preserve conditional spec-gap and unique-ID rules in local validation, and
  report native failure exit codes with fixed safe schema-rejection diagnostics.

- Route proven pre-execution validation failures to their exact supported
  authoring phase, preserving counted repairs, canonical publication and the
  architectural design gate. Reject unsupported phase identities without
  requiring a nonexistent plan or integration checkout.

- Give shared SDLC and Implement worker attempts a canonical one-hour wall-clock
  limit with a five-minute warning. Preserve heartbeat, stall, scope and repair
  guards, and reject obsolete assignment limits before dispatch. Failed owned
  Compose actions now retain bounded safe diagnostics and their command exit
  code while redacting runtime credentials and withholding sensitive output.

- Launch disposable native coordinators with a minimal inherited environment,
  exact private native home and isolated shell initialization. Require Codex
  login-shell and snapshot restrictions, keep authentication in its private store,
  and test synthetic credential exclusion through child and worker environments.

- Keep live worker runtime imports available through lease validation and the
  checked Compose action, then restore the complete prior import path. Cover
  missing leases, valid leases and execution errors in fresh-process regressions.

- Make SDLC preparation own the initial canonical contract commit, including
  exact admitted document inputs, publication provenance and interrupted-commit
  recovery. Acquire managed ownership at clean intake before authoring, retain
  clean promotion guards, and reject unrelated changes or unjournaled commits.
  Exercise this owner in three-tier composition fixtures instead of committing
  the canonical pair manually during test setup.

- Repair execution command dispatch after the execution-identity rename:
  preparation, worker transitions and failure classification now consume the
  canonical `--execution` argument. Align worker reconciliation with that
  interface and add command-level real-Git and failure-classification coverage.

- Isolate deterministic hook fixture imports from the verifier's runtime when
  checking a separate source catalog, and report fixture setup failures without
  exposing raw diagnostics or losing the verification report.

- Clarify commit prompt-hook ownership during SDLC startup: an eventual SDLC
  commit phase does not require a standalone root commit transaction before
  admission. Preserve default-branch protection and delegated commit authority.

- Add sealed, verifier-owned Git configuration profiles for disposable SDLC
  tests. Share validation across startup, workers, commit admission, evidence,
  resume and cleanup; exclude inherited configuration and attributes while
  rejecting local executable settings, foreign scopes and profile tampering.
  Preserve ordinary Git settings and hooks. Isolate regression fixture homes
  and restore their environment even after failed setup.
  Keep prompt-hook routing checks independent of the selected home directory's
  name while still rejecting SDLC command names and arguments.

- Require document coverage, phased delivery, source freshness and bounded
  execution regressions in the SDLC verifier. Check installed shared owners,
  remove duplicate aggregate test execution, align protected merge authority
  guidance and state unqualified native/remote delivery boundaries in reports.
  Isolate the shared commit-lock test from verifier Git configuration overrides
  while preserving production environment admission guards; correct the UAT
  fixture to follow the coordinator route with future work still pending.

- Align SDLC UAT routing, metadata and evals with promoted delivery slices and
  inherited regressions; complete the protected merge skill stateful contract.
  Bind protected merge intent to the validated review snapshot and reject SDLC
  qualification changes between approval and merge submission. Keep Stop
  continuation on the coordinator-selected phase instead of inferring UAT from
  aggregate feature-status labels. Reconcile steering templates with immutable
  objective snapshots and require qualification/admission/recovery regressions
  in the verifier merge-safety capability.

- Add portable source inventories, full obligation coverage and explicit phase /
  delivery-slice contracts; preserve canonical REQ/FEAT ownership.
- Use iterative task DAG validation, four-task integration batches and direct
  dependency handoffs. Private execution identities and changed state contracts
  now use v2; old runs are preserved without conversion.
- Add executed qualification and SDLC-owned protected direct-merge admission,
  run-level opt-in, ambiguous submission recovery and exact-result verification.
  Queues remain unsupported; live/native merge qualification is a separate gate.
- Reuse research/design in advisory SDLC modes and consolidate advisory spec
  traceability in align; retire sdlc-align-specs without a compatibility alias.

- Repair fork Required CI discovery when GitHub omits both run and commit PR
  associations. Resolve a unique current fork/ref with shared check-suite
  provenance validation, preserve same-head rerun updates and fail-closed
  ambiguity handling, and expose sanitized discovery diagnostics.

- Add explicit-only `review-github-issues` for selected GitHub issue triage,
  evidence-based disposition and file-only implementation plans. Keep valid
  low-priority work open, verify saved project plans before acceptance, preserve
  existing edits, and leave implementation and Git/PR publication to maintainers.
  Keep nested research/design advisory within the current host mode so their
  handoff neither blocks the authorized save nor exposes a user-visible plan.

- Review contribution correctness, safety and supported behavior before repairs
  and root-owned canonical spec reconciliation. Add per-project outcomes,
  missing-spec bootstrap and exact final-diff assessments to ordinary PR review.
- Support bound contributor forks through trusted intake, journaled non-force
  publication and protected merge completion. Version review/intent evidence to
  v2 and private task state to v3; require a drained, protected bootstrap before
  live activation.

- Extend ordinary PR readiness, merge settlement and result verification to
  independent fixed 24-hour budgets. Preserve caller checkpoint deadlines,
  protected merge checks and transaction identity across explicit continuation.

- Align Nebius inspector path initialization with the existing SDK import pattern
  so the complete skills CI Ruff gate passes without suppressing import-order checks.
- Document the intentional workload-identity exception boundaries for the pinned
  Ruff gate, preserving error sanitization, cleanup, and reconciliation identities.
- Register the Python scaffold's default `e2e` marker so fresh bootstrap succeeds
  with pytest 9.2 while retaining strict marker checks and fast-lane exclusions.
- Place Tavily bridge executable fixtures under a private temporary home directory
  so Linux tests honor the same executable-ancestry checks as production.

- Document SDK-first Kubernetes workload identity for Nebius IAM APIs and direct SecretStash access. Add exact OIDC trust and renewable projected-token helpers; separate resource grants, application-secret refresh and optional ESO 2.10.0+ synchronization.

### Added

- Add `jira-report`, a company-neutral, read-only Jira MCP reporting skill with
  `--user`, `--date` and literal `--title` filtering. Report ticket number, title,
  latest dated involvement and current status; include authored comments and
  explicit credited contributions while exposing incomplete collection. Add
  portable metadata, plugin/catalog registration and synthetic trigger/output evals.

- Add `github-report --project FOLDER` with exact descendant-path filtering,
  confirmed Project work and a separate Unclassified work table that retains
  personal PR/issue activity with unknown folder membership. Preserve whole-PR
  metrics, contribution/date rules and explicit partial coverage.

- Add `github-report` for read-only personal GitHub manager reports, with a
  rolling 90-day default, past/current `--date`, comma-separated `--repo`,
  table-only output with projects/folders from paginated changed files, linked
  issue/PR outcomes and whole-PR line/commit metrics. Omit opening highlights
  and the My role column while retaining accurate contribution wording. Preserve
  typed GraphQL access/rate errors when gh exits nonzero and request `--repo`
  clearly outside a checkout. Keep partial evidence explicit and reporting independent of private tools, GitHub writes, automatic files and productivity scores. Remove stale
  plugin entries for the already-retired `sdlc-align-specs` folder during catalog
  reconciliation.

- Extend `ai-agent-design` with provider-neutral rules for derived-context
  lineage and revocation, mandatory-context budgets, bounded artifact access,
  cache eligibility, final request enforcement, credential boundaries, fenced
  execution, atomic successor admission, telemetry semantics, capacity, and
  acceptance-trial integrity. Add synthetic trigger and quality cases, preserve
  advisory scope and host invocation, and distinguish static from runtime proof.

- Capacity planning now resolves explicit/conversation/local-doc designs, defaults
  to all regions and automatically checks a selected tenant. Remove its public
  `--project` selector; group tenant totals by region and leave project
  eligibility explicit. Add an offline scope helper and Nebius Python SDK GPU
  advice inspector with bounded pagination, timestamp/state handling and
  non-additive preset evidence. All-region quota-request mode prepares values
  only; cloud scripts use the SDK, never non-SDK request adapters. Expand source,
  scope and regional report evals and wire inspector tests into CI.

- `nebius-capacity-planning` tenant/region/profile selectors, quota-check and
  explicit human-account quota-request modes, plus an offline reserve-multiplier
  planner. Requests require verified shortfalls, duplicate checks and readback;
  design-only use remains independent of cloud credentials.
  Enforce the planner input bound in UTF-8 bytes and return structured errors
  for invalid encodings and numeric exponents. Align the report template with
  explicit quota-request receipts and pending-versus-usable allowance states.

- Make capacity reports directly useful for provisioning review: include the
  selected profile, exact per-pool presets/counts/boot disks, control plane,
  storage/network, surge/growth, external prerequisites and unresolved gates in
  the opening summary. Preserve container identity across split allocation
  tables and route Nebius documentation fallbacks through available Tavily.
  Add a synthetic multi-container, multi-pool output evaluation.

- Include every shared hook runtime helper in expected-file reporting and
  update counts, and request restart for runtime-only changes in all install
  modes. Explain missing skill ownership markers and how copy installers can
  discard them; preserve unmanaged skills and unowned hook files.

- Add phase-coded redacted Grafana MCP diagnostics and run offline setup checks
  before online identity validation. Keep local stdio and protected token files;
  document cache-age and scheduled retrieval as heuristics, preserve child exit
  status and require restart even when retrieval returns the same token. Add
  failure-ordering, redaction and lifecycle regression coverage.

- Preserve multiline Implement and SDLC task contracts through assignment
  serialization, including schema examples, acceptance checks and ownership
  lists. Reject empty or duplicate fields and malformed task headings before
  preparation; cover the parser and real-Git assignment boundary.

- Harden Tavily executable symlink checks and reject disabled selected Codex
  entries. Assert OAuth follower ownership, callback counts and delayed-probe
  behavior; document the manual macOS qualification boundary.

- Pin the opt-in Tavily bridge with a hash-guarded callback-readiness repair,
  scoped probe timeout, and loopback OAuth recovery regression fixture.

- Configure selected Tavily through a locked mcp-remote OAuth bridge in both
  setup skills, using ordinary client launch, separate private file stores and
  callback ports. Add standalone preparation, integrity and selected wiring
  checks; document maximum authentication timeouts, native migration/rollback
  and the distinction between simulated recovery and observed token expiry.
  Preserve unrelated native settings, OAuth stores and research routing.

- Add adaptive research checkpoints and an explicit optional Tavily Research
  workflow to research and both native search policies. Preserve quick-fact
  routing, verify decisive original sources, prevent duplicate jobs after
  ambiguous completion, and distinguish direct allowances from unenforceable
  service-internal limits. Refresh only selected skill files and instruction
  sections; retain native controls and separate runtime/quality evidence.
  Align the UI prompt to inspect local files before conditional internal searches.

- Retire Context7 from setup defaults and the supported optional catalog. Align
  Codex, Claude, design, brainstorm, research and Nebius documentation routing:
  available vendor documentation tools, then Tavily against official sources,
  then disclosed official-web fallback. Preserve selected-scope removal and
  native credential ownership without automatic installation or hook refresh.

- Use hosted Context7 HTTP OAuth in the Codex recovery baseline and optional
  Claude catalog. Align native setup guidance, endpoint-drift fixtures and
  canonical evals; preserve explicit selection, unrelated configuration and
  separate registration, authentication and fresh-tool evidence.

- Add optional native Tavily OAuth setup to config-codex and config-claude,
  with selected Codex keyring storage and compact documentation/search routing.
  Document purpose-specific Search, Extract, Map, Crawl and Research workflows,
  preserve vendor-specific routes and keep registration/auth/runtime evidence
  separate. Extend focused fixtures and canonical evaluation cases.

- Align `config-codex`, `config-claude` and `nebius` around the public
  `nebiusDocs` MCP: native configuration options, documentation-first routing,
  cited official-page fallback, optional-registration checks and eval coverage.
  Preserve existing integrations and separate endpoint reads from fresh-agent
  activation; documentation lookup does not install servers or submit feedback.

- Fix the capacity calculator so known runtime or finite-limit demand that
  already exceeds capacity remains a violation when other terms are unknown.
  Expose auditable known subtotals while keeping incomplete totals and margins
  null; cover mixed known/unknown and inactive terms with regression tests.

- Add `nebius-capacity-planning` for design-first Nebius resource sizing, per-container Kubernetes requests/limits, failure and rollout headroom, optional read-only quota/region assessment and verifiable costs in `docs/nebius-capacity-planning.md`. Include an offline arithmetic helper, reusable report template and synthetic evaluation cases.

- Update the Nebius validation environment to aiohttp 3.14.4 and its required
  yarl 1.25.1 dependency, addressing the aiohttp security advisories while
  preserving an installable pinned environment.

- Emit the independently observed image digest after verifying every immutable
  alias against publication evidence; keep malformed and conflicting values blocked.

- Stop catalog installation before replacing runtimes used by retained custom
  capture registrations. Preserve their files and settings for owner
  reconciliation, and cover both native hosts through the full installer.

- Keep the shared workflow engine parseable on Python 3.11 and align commit
  contract checks with coordinator-owned worker completion.

- Preserve admitted SDLC phase receipts across owner-linked delivery-only spec
  settlement. Keep new admission strict and reject changed execution contracts,
  missing impact ancestry, altered records and unadmitted historical evidence.

- Preserve rejected SDLC fixtures and report their failed admission without
  entering dependent hook tests. Read lightweight evidence from the current
  accepted-objective schema, reject retired prompt-binding evidence, and keep
  semantic PASS requirements intact. Retain bounded failed-test identifiers and
  exit codes in suite failures without exposing raw diagnostic output. Align runtime lease, session ownership,
  coordinator schema and bounded test-budget documentation with the redesign.

- Qualify the installed Codex Implement workflow in a fresh disposable
  multi-tier trial: four isolated tasks, native overlap and slot refill,
  specification ownership, local delivery, unchanged fresh continuation,
  application/database/restart semantics, canonical validation and exact cleanup.
  All 11 deterministic checks and 17 live lifecycle stages passed; preserve
  failed-trial history and keep arbitrary-plan and live Claude limits explicit.

- Wait for Implement Test service health before application checks and after
  the API restart. Bound startup polling, reject invalid inventories and failed
  services, and share lifecycle error types across imported helpers and the CLI.

- Prepare Implement's integration checkout before initial specification
  publication. Journal and verify the exact canonical-pair commit before
  freezing execution; preserve source identity and unrelated dirt. Reject
  uncommitted or ignored canonical inputs, unrelated bootstrap changes and
  publication during incomplete allocation; recover only the journaled tree.

- Validate completed Implement assignments against their immutable historical
  bases and the hash-linked final owner specification reconciliation. Reject
  changed execution contracts and broken lineage without mistaking a legitimate
  final spec receipt for stale worker provenance.

- Require self-contained Implement task contracts before plan locking and
  dispatch. Carry concrete interfaces, schema, fixed values and constraints in
  assignment fields, and include the verifier's tier contracts in its public
  fixture request.

- Keep Implement Test's public invocation receipt with the active fixture's
  native observations so lifecycle semantic validation can consume the
  launcher's output. Add a regression across the launcher and lifecycle
  ownership boundary without writing verifier evidence into product run state.
  Distinguish failed intake from incomplete native observation and retain only
  bounded diagnostic counts and allowlisted blocker codes.
  Preserve failed-test corrective actions when exact cleanup succeeds.
  Replace the launcher's forced Git-read-only sandbox with a scoped native
  permission profile for the owned fixture, with native effective-configuration
  checks across active layers. Require runtime Git permission
  before Implement edits canonical specs, and report unavailable permission.
  Give the verifier exclusive ownership of the fresh post-delivery continuation.
  Observe ephemeral workers through the owning native App Server, with bounded
  metadata snapshots, terminal-failure handling, and exact process cleanup.
  Preserve refill evidence across separate termination and admission snapshots,
  while rejecting interrupted peers and replacement starts before admission.

- Bind required workflow references, supporting owner instructions, and the
  worker result schema to Implement's immutable execution basis. Reject changed,
  missing, or symlinked contract inputs before dispatch, and include sensitive-data
  regressions in the required Implement Test profile. Complete Implement's
  stateful-workflow usage and input sections without changing its public interface.

- Align merge recovery routing, release/image workflow ownership and publishing evidence; preserve exact-result CI and use disjoint release/manual image aliases. Match image trigger guidance and the repository example to those lanes.

- Fix local skill ownership when switching between an individual skill and its
  parent catalog, preserving unrelated-source and unmanaged destinations. Stop
  reporting intentional identical shared-hook payloads as duplicate destinations;
  conflicting payloads still fail preflight.

- Replace prompt-file orchestration with direct conversation objectives and
  explicit cross-session continuation. Rename Task Implementer and its verifier
  to `implement` and `implement-test`; retire capture hooks, persistent lanes,
  unrelated-objective queues and obsolete state without aliases or conversion.
- Share Worktree execution primitives across Implement and Agentic SDLC: frozen
  objective/spec/plan bases, fresh task worktrees, deterministic slot refill,
  exclusive runtime leases, writer quiescence, retained recovery evidence and
  verified local delivery. Guard canonical spec publication at its owner boundary.
- Repair steering handoffs and retained-wave delivery, resumed verifier ownership,
  worker-owned runtime lease consumption, result screening and whole-bundle
  customized-hook preservation. Route steering through ordinary specification
  reconciliation and reject obsolete worker commit authorization.
- Align SDLC phase evidence, both verification skills, installers, metadata and
  documentation with direct intake. Separate deterministic, installed, native
  and application proof; retire only exactly owned capture payloads and preserve
  customized hooks, private history and retained worktrees.

- Reconcile Agentic SDLC verification evidence after the completed source live
  trial. Record observed application and nested-workflow results while keeping
  aggregate certification PARTIAL and installed-runtime limits explicit.

- Resolve SDLC canonical-spec reconciliation against the registered integration
  scope before promotion and the exact primary revision afterward. Preserve
  delivery-only plan settlement, interrupted promotion recovery, primary-anchor
  safety and strict worktree identity checks.

- Repair the SDLC preflight's stale troubleshooting contract lookup after the
  handoff rules moved into their canonical reference. Check both the reference
  link and its rules, with regressions for missing handoffs and authority limits.

- Repair Agentic SDLC post-promotion documentation routing and raw-commit
  authorization guidance. Require owner-executed three-tier test receipts
  instead of nonempty logs, derive GUI counts from owned Playwright UAT, and
  repair stale diagnostic capability discovery. Preserve failed attempts and
  exact promoted source/image identities without changing public commands.

- Refactor troubleshooting around adaptive failing-path evidence, conditional domain
  guides and preserved causal/authority contracts; introduce bounded selective
  collection and schema-v2 repeated-trial accounting, plus isolated diagnostic
  qualification fixtures and direct helper/hook CI coverage. Native qualification
  and actual user installation are separate from deterministic source validation.

- Preserve sanitized completion-candidate diagnostics and original failure exit
  codes in the protected-merge template. Add executable workflow regressions
  for target output, failure propagation, and environment-secret nondisclosure.

- Enforce predictable PR checkout completion through the canonical transaction:
  preserve remote-only reviews, switch back after local review, fast-forward only
  eligible original/default refs after verified merge, and retain publication
  checkout policy. Journal resumable effects separately from publication heads;
  report local completion independently of exact-result CI/Pages and deletion.
  Upgrade strict task/checkpoint/closure schemas together without legacy replay.

- Make Grafana MCP setup fail closed on unreadable or malformed registration
  discovery, reject unapproved drift before identity/token writes, and require
  executable equivalent wrappers. Cover repeated setup, one-time renewal,
  rejected drift, and discovery failures with state-preservation regressions.

- Make create-pr stop at a reviewed PR by default and run complete nested
  code-review before publication. Explicit combined create/review-and-merge
  delegates once to merge-pr; every unmerged PR refreshes review-pr readiness.
  Remove create-pr --prepare-only and preserve publication checkpoint ownership.
  Align the skill picker description and distinguish action requests phrased as
  questions from informational questions about merging behavior.
- Exclude orchestration checks by authoritative Actions producer provenance,
  not display names, so matrix-expanded pending/cancelled CI writers cannot
  self-gate when trusted. Unknown origins and real validation remain gated.

- Recover stale, empty provisional PID files left by interrupted Grafana MCP
  token-refresh initialization, while preserving unsafe or ambiguous lock state.

- Make scaffold directory-replacement fixtures deterministic on Linux by
  retaining the original inode and asserting a distinct replacement identity.

- Route project/component creation, including Python-only projects, through
  implicitly selectable scaffold-project under the original task authorization.
  Keep existing Python maintenance direct and digest checks internal.
- Add closed Python package/library, CLI, API and systemd candidate generation,
  root-unit support, semantic binding and post-apply uv readiness with target
  serialization, environment isolation and repeatable installed-wheel checks.
  Keep static application distinct from dependency/environment readiness.

- Use independent, fixed 10,800-second budgets for PR readiness, merge settlement,
  post-merge verification and release execution. Persist release verification
  deadlines across repeated checks and reruns; only explicit resume renews them.
  Existing checkpoints keep their deadlines until resume. Timeout preserves
  progress, leaves GitHub work running and reports the exact resume command.

- Read protected merge results through GraphQL instead of the result field
  removed in REST API `2026-03-10`. Bind result evidence to the exact merged PR,
  head and target before completion, checkout or publication effects.

- Unify ordinary and Dependabot PRs, including Docker, behind local review,
  safe repairs, fresh head/base review and CI, then explicit operator-dispatched
  protected merge. Remove the dependency metadata producer and rollout toggles;
  keep the numeric operator list as the only merge-specific variable.
- Require operator-dispatched positive-review intents in completion and CI
  checkout. Automatic events report CI or recover admitted completion only.
  Preserve bootstrap evidence and distinguish source, installed, CI and live
  acceptance; keep standalone review, preparation-only and publication ownership.

- Revalidate merge receipts at each CI checkout boundary with read-only job
  permissions and process-local fetch credentials. Reject write requests through
  completion verification and return pending status consistently.

- Use per-job built-in Actions tokens, a CI-only required aggregate, guarded
  direct merge and recoverable explicit result-CI/Pages publication. Stop
  for unsupported queues or workflow-file
  permissions. Remove custom-App setup without changing Agentic SDLC.

### Protected ordinary merge

- Route ordinary create-pr and complete release/chart/image publication through
  local review-pr, safe canonical repair commits and a shared GitHub Actions merge
  owner. Add explicit create-pr preparation-only mode; exclude Agentic SDLC.
- Add authenticated exact-head/base review evidence, deterministic protected
  broker and reusable templates, with no PAT or bypass fallback.
- Make Helm/image preparation content-only and tag/push primitives bind the exact
  verified merge result and annotated tag object; align generated templates.

### Publish release continuation

- Made `publish-release` default to complete publication with waiting, including
  current repository changes through create-pr's canonical commit owner.
- Added private resumable checkpoints, visible approval waits within phase budgets,
  bounded CI/queue waits, exact merged-commit tagging from an isolated clone,
  recoverable annotated tag objects and downloaded-asset verification.
- Replaced raw-commit shell preparation with content-only primitives and aligned
  generated helpers, owner handoffs, public help and deterministic regressions.
  Existing project-local helper copies and personal installations are unchanged.

### Branch update skill

- Add the small, explicit-only `update-branch` skill to merge origin’s live
  default into a clean current feature branch, with local-work protection,
  clear-conflict resolution, ancestry checks and no branch switching or push.
- Explain how to recover from a dirty-checkout block: review, stage, and commit
  local work, then rerun `update-branch` once the working directory is clean.
- Scope worktree blocking to Git linked-worktree registrations for the current
  branch. Allow unrelated worktrees, container folders and stale metadata alone;
  preserve matching locked/prunable registrations and active workflow guards.

### Python testing guidance and optimization

- Strengthened `python-project` with behavior-first unit/integration and optional
  contract/E2E guidance, lowest-layer regressions, fixture and mocking rules,
  pytest 9/importlib/strict xfail, explicit pytest-socket permissions and opt-in
  external tests. Fast hermetic integration/contracts run on PRs; xdist is optional.
- Added isolated installed-wheel smoke with entrypoint/resource checks and
  executable rendered-template regressions across Python 3.11-3.13.
- Repaired `optimize-pytest` examples to bound last-failed selection, isolate
  coverage artifacts, preserve effective safety options and compare test identities.
  Testmon feedback intersects affected tests with the same safety exclusions.

### Design and Git workflow changes

- Allow explicitly requested new PR branches in private execution repositories
  while preserving a dirty caller. Freeze the remote base and absent target,
  retain canonical commit and push gates, and bind the created PR without
  replacing the original authority or absorbing unrelated work.

- Make `design` load and apply relevant `nebius`, `ai-agent-design`, `ai-stack`
  and `app-stack` workflows, reusing AI component decisions before application
  selection. Add Nebius design-only advice for fixed or undecided providers
  without credentials or cloud preflight. Missing specialists use `research`
  with official sources first, marked reputable community fallback and explicit
  uncertainty; add routing, fallback and non-mutation evaluation cases.

- Extend `design` with conditional standalone HTML guidance: one offline
  single-file contract, a shared warm-neutral theme and document/report/presentation
  profiles. Include accessible optional interaction, responsive layouts, complete
  printing, safe embedded data and ten artifact acceptance checks; add profile
  quality cases and preserve planning authority and existing routing boundaries.

- Strengthen `merge-pr` completion evidence with method-correct result SHAs,
  remote destination ancestry, authoritative queue entries, and separate
  result-commit CI outcomes with a one-hour observation limit. Defer branch
  cleanup while queued and add fixture-backed behavior evaluations.

- Add conditional README design guidance to `design`: an adaptable reader-first
  outline, early TOC, verified quick-start path, concise formatting and links to
  deeper documentation. Preserve existing triggers and planning authority;
  add README quality cases and routine-edit routing boundaries.

- Separate root Git task authorization from individual commit attempts. Safe
  no-commit retries reuse the original commit, commit-push or PR task; standalone
  tasks still allow one actual commit. Begin before branch movement, including
  clean starts, and finish completed, cancelled or zero-commit tasks explicitly.
- Freeze PR target sets and dependency order, record forward base/dependency
  synchronization, and validate merge order on an exactly cleaned temporary ref.
  Preserve per-attempt review, normal hooks, Worktree/SDLC ownership, inherited
  Git-writer locking, secret checks and required human approval. Root schemas
  change together without converting old authority; delegated schemas stay intact.

### Fixed

- Make the factory source epoch regression deterministic when aggregate and
  integration commits share a timestamp. Verify checkout and branch ownership,
  exact parents and source trees without requiring different commit hashes.

- Validate synchronized PR publication against the authoritative live base ref,
  and settle proven successful pushes after concurrent PR closure or merge.
  Preserve open-PR and write-permission checks before every new push.

- Keep independently completed merge operations settled when retained older
  intent artifacts fail the current schema, without admitting old authority.

- Let explicitly invoked agent-auth setup complete bounded browser sign-in for
  an expired human session while suppressing authentication diagnostics. Keep
  diagnosis, runtime verification and previews non-browser. Validate managed
  group membership before adding permissions, and align both auth skills and
  regression cases with these boundaries. Retain post-write membership
  verification and use IAM v2 for project metadata reads. Correct stale hook
  installation test totals to include the four shared runtime files.

- Isolate native workflow CI fixtures from runner-installed system Git filters
  and run the owned-origin safety regressions in the same test step.

- Synchronize the Codex plugin's commit-intent status message with its owning
  hook template so packaged plugin validation passes.

- Correct portable course-build packaging for virtual ZIP member paths and empty
  symlinked publication roots; clarify copied-template build prerequisites.

- Add reusable build/check, deterministic archive and publication-budget templates
  to `create-learning-course`, with project-owned renderer adapters and copied
  presentation assets. Keep bulky downloads external, explicitly allow scoped
  companion links, and distinguish reading portability from runtime delivery.

- Standardize `create-learning-course` typography and presentation: numbered
  Official references, bulleted next-step options and a standalone course
  Glossary. Remove published mission/syllabus sections while retaining unique
  learner context; align starter assets, regression checks and evaluations.

- Require exactly one course-level Glossary and Where to Go Next in
  `create-learning-course`, shared by all lessons and guides. Consolidate local
  entries while preserving meanings and first-use teaching; align templates,
  checker, regression tests and evals. Lessons end with Mental model and
  optional References; glossary keys remain unique and sorted A–Z. Reject
  appendices placed before teaching or wrapping lessons/guides, including
  content before the appendix heading.

- Ground `design` in the selected project's design documents and executable
  code, give code precedence over conflicting prose, report discrepancies and
  redesign unintended conflicts. Support confirmed unused prototype refactors
  without compatibility shims unless requested; default to non-mutating plans,
  allow explicitly requested implementation subject to host mode, and keep
  canonical document publication with `maintain-project-specs`.

- Aligned the project-instructions README flow, target and write boundaries with
  authorized native human-rule repair; managed generation retains its receipt
  and guarded helper requirements.

- Removed the global per-script Run/Execute approval requirement for necessary
  work already authorized by the user. Check the full global instruction file
  for the obsolete gate, including human-owned text outside managed regions,
  and preserve explicit read-only limits and real tool controls.

- Reuse task authorization for necessary new credentials and secrets, keeping
  secure storage and uncovered access changes explicit. Align native global
  templates, troubleshooting guidance and spec-owner routing; allow focused
  repair of explicitly selected human-owned project rules without repeated
  approval or a generated-rule receipt. Preserve managed ownership checks.

- Clarified headless Playwright Test as the default for permitted full-course
  browser checks, preserving visual/accessibility coverage, pending evidence
  and restricted request scopes; aligned the two SDLC GUI catalog descriptions.
- Refresh live-test loopback endpoints before validating a restart receipt,
  and clear earlier restart proof before another attempt. Reject unowned,
  public or mismatched runtime bindings without publishing replacement evidence.
- Recreate owned live-test containers after checkout or dependency changes so
  restart checks use current Compose metadata; rediscover dynamic endpoints
  after recreation and restart while retaining the database volume.
- Added classified recovery for failed combined validation after SDLC task
  integration, retaining failed-wave evidence and requiring counted corrective
  dispatch, safe cleanup and original-oracle resolution before promotion.

- Bound headless live-test acceptance to owner-recorded clean builds and the
  running web image, rejecting stale deployments, web mounts and wrong endpoints
  before browser launch and at independent checkpoints.
- Replaced native desktop capture prerequisites for web SDLC acceptance with
  four owned headless Playwright Test stages, frozen independent assertions,
  hashed traces/screenshots, API/database checkpoints and owned restart evidence.
  Keep mode retains the application and evidence while closing browser processes.
- Pinned Playwright MCP to 0.0.81 with headless isolated Chrome defaults in
  Codex and Claude templates. Native desktop acceptance remains separately declared.

- Added an evidence-bound transition for recovered pre-promotion SDLC
  environment blockers, preserving failed trials and repair budgets.
- Prevented aggregate live-evidence collection from certifying a three-tier
  lifecycle with a missing or failed required browser capability gate.
- Rediscover dynamic live-test ports after service restart while verifying
  retained database-volume identity before browser and API persistence checks.

- Defined the SDLC startup JSON ownership lock and required hook-discovery
  verification before phase dispatch; an empty lock cannot establish a run.
  The live verifier now rejects unregistered execution and requires an immutable
  startup observation for phase and final PASS, preventing late certification.
  Its file-location loader resolves sibling validators independently of cwd.

- Removed a stale blanket remote prohibition from the SDLC test instructions;
  the shared owned-local-origin guard remains the single admission rule.

- Routed repair revalidation through `align` and added an owner-managed route
  refresh that archives prior progress, preserves budgets, and reruns every gate
  when installed route policy changes. Retired owner names are not accepted.

- Allowed an integrated SDLC coordinator to prepare an appended corrective wave
  after prior waves finish, preserving completed tasks and the existing TDD base.

- Enabled pre-commit live runtime validation for one verified SDLC worker
  assignment. Task identity, scope, active batch and Git lineage are checked
  before Compose runs; integration and promoted UAT evidence stay separate.

- Prevented the SDLC execution secret scanner from treating dynamic CSRF cookie
  lookups and runtime secret factories as literal credentials. Bounded expression
  parsing preserves rejection of quoted secrets and malformed assignments.

- Clarified that the local SDLC live test permits fixed public image pulls and
  pinned Python dependency downloads at build time while requiring a local-only
  runtime. Aligned capability capture with dedicated-browser creation and
  routed documentation completion through the current general `align` phase.

- Made dedicated SDLC browser cleanup resumable after process exit precedes
  receipt persistence. Fresh PID and process-group absence is required;
  remaining groups, reused identities and inspection failures still block.

- Corrected SDLC plan-authoring and state-layout instructions to use the
  execution validator's adjacent `.plan.vN.md.lock` marker. The documented
  `.plan.vN.lock` filename was rejected as an unlocked plan.

- Admit newly published SDLC specs to Git tracking before strict planning gates,
  with canonical-pair-only staging and preparation-owned contract commits.
- Bind live workflow phase evidence and Docker Compose to the registered SDLC
  integration checkout before promotion and the exact primary checkout afterward.

- Removed the fresh-project refinement deadlock: a read-only requirements
  readiness check now admits context/design, while full prompt-impact
  settlement still requires ready design before planning and execution.
  Missing canonical specs receive an owner-managed draft-pair bootstrap that
  preserves existing counterparts and makes no design-readiness claim.

- Repaired disposable SDLC Git admission with one verifier-owned local bare
  origin per fixture. Creation, validation, resume and cleanup share exact
  ownership and frozen-baseline checks; inherited command configuration,
  external/extra remotes, unsafe storage and altered push guards fail closed.
- Renamed the SDLC live action to `--create-live-test` and consolidated evidence
  input under `--live-evidence PATH`; retired flags have no aliases. Canonical
  Docker/browser results now resolve through the owned profile generation,
  validating its identity and Git history independently of the aggregate.

- Fixed concurrent first-use Worktree state creation before lifecycle locking.
  Directory creation now converges when another caller wins, while canonical
  path, symlink, file-type, and private state permission checks remain active.
  Added deterministic race injection for both directories and unsafe winners.

- Corrected SDLC golden-path ordering so prompt intake establishes coordinator
  ownership before requirements authoring. The live-evidence collector now
  accepts all required skill owners, including `align`, and its regressions
  run in the full deterministic verifier. Updated requirements guidance to
  the current prompt-v3 contract. Replaced stale static prose assertions with
  current operational clauses and normalized whitespace, with removal-based
  negative controls so missing workflow duties still fail. The readiness
  matrix now reports the executed canonical receipt check instead of a
  nonexistent lifecycle-dependency capability.

- Removed commit/commit-push's required leading invocation grammar. The root
  agent now interprets action requests semantically and binds a separate,
  nonauthorizing root-turn receipt during canonical preparation. Enabled natural
  language selection on both hosts while preserving one-use claims, delegated
  workflow ownership, candidate review, default-branch controls and replay
  rejection. Unrelated prompts no longer overwrite active authorizations.
  Receipt-capture failures now report fixed nonblocking reasons without raw
  input or a usable digest; native host fixtures verify identity handling and
  preservation of earlier state after validation failure.

- Replaced shared-runtime ancestor searches with declared, verified support
  bundles across scripts and hooks. Validate the loader and transitive source
  before execution, reject unsafe paths and conflicting module caches, and
  distribute the complete support set through local and native installations.
- Made Codex permission preflight inspect target state through reviewed source
  without executing installed helpers. Preserved audit results and explicit
  permission repair. Required successful regular-file digests for SDLC payload
  parity so matching read failures cannot pass.
- Clarified independent Codex and Claude installation/use. Existing per-agent
  locks, private state and within-agent workflow coordination remain intact;
  cross-agent execution and handoff are outside the supported contract.

- Corrected SDLC hook payload parity checks to use each file's authoritative
  source root, including shared runtime files and the lifecycle arbiter.
  Added both-host regression coverage with a changed-payload negative control.
- Made the Codex configuration checker compare hook registrations through the
  canonical source projection, accepting direct template commands and installed
  runtime wrappers while retaining complete-entry matching and extra hooks.
- Made malformed independent quality-grade assertion collections report
  `UNAVAILABLE` instead of aborting skill evaluation; well-formed incomplete
  grades still report `FAIL`.

- Corrected Implement’s sequential and recovery worker fallback to use
  the executing agent, its private home and a fresh session identity. Claude
  uses native print mode without a permission override; existing exact-start,
  immutable-result and recovery guards remain enforced. Private launch flags
  now use host-neutral names without aliases.

- Added the native Implement and SDLC harness regression suites to
  skills CI, covering host selection, cross-host resume rejection, verifier
  fixtures and live-procedure routing. Corrected remaining shared-workflow
  README paths and session wording to use the selected agent.

- Aligned all 71 source skills for Codex and Claude execution, including native
  Help forms, invocation boundaries, shared private-state guidance, and 213 new
  host-routing eval cases. Preserved existing metadata, public workflows,
  resources and product-specific configuration behavior. Moved the detailed
  SDLC live-test procedure into an explicitly required conditional reference.
- Added Claude-native SDLC worker dispatch, verification fixtures and isolated
  workflow test homes. Preserved existing Codex state formats; cross-host trial
  reuse is rejected. Private helper interfaces now use `--agent-home` and
  `--agent-binary` without old flag aliases.
- Added session-bound Claude instruction discovery for the existing project
  `AGENTS.md` transaction, with native imports, source-digest checks, private
  local instruction context and unchanged approval/recovery ownership.
- Rejected writable hook runtime ancestry, linked or writable cached payloads,
  and writable continuation counters. Added negative tests for both agents and
  repaired stale SDLC verifier ownership assertions.

- Made align-skill distinguish Agent Skills fields from repository and native
  host rules using safe typed YAML. Preserve each skill's working behavior and
  native controls, disclose strict-format exceptions, and verify actual pinned
  npx discovery, resource/executable parity and repeat installation for both
  hosts in disposable locations. Added offline regressions and a separate CI
  installation check; PyYAML is now an explicit validator dependency. Resource
  validation handles Markdown titles, URLs, extensionless files and malformed
  paths without aborting the catalog. Native evals resolve task-owned temporary
  root aliases before containment checks. YAML validation preserves merge
  overrides and sequence precedence while rejecting duplicate explicit keys;
  the SDLC catalog-test fixture includes the validator's shared dependencies
  and detects setup errors instead of treating them as expected rejections.

- Fixed false `STATIC_PASS` results in `config-claude` for regular files used as
  private storage roots and malformed role frontmatter delimiters. Added
  regressions for both invalid states and preserved read-only inspection.

- Preserved existing operator delegation policy during hook reinstalls for both
  agents, so an explicit opt-out is not replaced by the bundled example.

- Fixed the default combined install rejecting existing managed hook
  registrations during upgrades to the shared host runtime. Both preflight and
  installation now reconcile those entries automatically; unchanged reruns
  create no additional backups. Custom handler and entry options remain
  protected, with both-agent upgrade and idempotency regression coverage.

- Aligned cross-agent installation and execution: standalone helpers resolve
  trusted installed runtime support, Worktree shares Commit's selected-agent
  lock, and initial SDLC project coordinators can invoke internal phase skills.
  Added regression checks for both hosts, unsafe runtime imports, and missing
  dependencies. Skill evals reject symlinked/special payloads and require actual
  skill content in Codex read output before confirming activation.

- Improved `nebius-audit-log` with mandatory tenant-aware caller verification,
  first-page audit access proof, explicit investigation selectors, verified
  region discovery, offline previews, typed safe errors and bounded execution.
  Added partial/resumable reporting, status/correlation evidence and privacy
  regression tests. Removed implicit actor/region fallbacks, unbounded `--all`,
  raw payload passthrough and raw-only formats; updated docs and evaluations.
  Reject abbreviated flags so removed options cannot resolve to other flags.

- Closed a tracking gap in the `create-learning-course` HTML checker:
  `attributionsrc` is rejected alongside hyperlink `ping`, including empty and
  valueless attributes. Added parser and CLI regression controls while keeping
  ordinary HTTPS reference links valid.

- Standardized `create-learning-course` lessons across subjects: conceptual
  titles; Objective, How it works, Practice and final Mental model; integrated
  definitions, prerequisite connections, purpose, mechanism and worked examples;
  contextual abbreviation explanations; and a core diagram inside every How
  it works. Aligned Markdown/HTML templates, styles, review guidance and evals.
  Added lesson-local section/diagram validation with malformed-layout controls;
  preserved complete teaching, seven-section practical guides and safety gates.

- Aligned `nebius` partial-operation recovery: group membership failures retain
  both the completed group and pending membership identities with the original
  sanitized error code. Provisioning rejects invalid readiness budgets and
  callbacks before creating resources; added focused regression controls and
  matched the README and API/IAM guidance to these behaviors.
- Expanded `nebius` into six infrastructure categories with current official
  sources, a service coverage catalog, portable Python provisioning assets and
  compute, Kubernetes and storage inspectors alongside VPC/quotas. Added shared
  bounded SDK operations, explicit identity/adoption, dedicated IAM group checks,
  credential partial-success recovery and a common inspector JSON envelope.
  Removed obsolete IAM/bucket helper paths and privileged host shell automation;
  documented breaking interfaces, active diagnostics and lifecycle ownership.
  Added pinned offline SDK validation, regression tests and trigger/quality cases.

- Aligned the `create-learning-course` source checker with its literal-listing
  and CLI error contracts: unescaped comments/declarations in source now fail,
  and malformed reference URLs produce HTML validation errors. Added focused
  regression controls, short-help and partial-scope trigger cases, and a
  read-only course-review quality case. Starter lesson sections now use
  semantic headings consistently in Markdown and the HTML fragment.
- Hardened the `create-learning-course` checker against missing HTML attribute
  values so malformed navigation, viewport and SVG metadata produce ordinary
  validation failures. Added command-line success, malformed-input, strict-flag
  and side-effect-free help tests and documented its exit statuses.
- Reworked `create-learning-course` around a reusable light, self-contained
  HTML textbook standard: definition-first competency progression, complete
  teaching, contextual accessible SVGs and consistent seven-part practical
  guides. Added research-backed design references, portable templates,
  bounded read-only HTML/source checks and output-quality cases; removed the
  split-page and learner-history starter defaults. Hardware, language and
  runtime qualification remain course-specific, with separate evidence lanes.
- Clarified `implement --help` for lane retirement after the primary
  checkout changes branches. Help now warns that default current-directory
  lookup may resolve another workspace and shows a public-safe placeholder
  example targeting the project directory inside the existing lane, without
  changing the five-action interface or removal safety gates.
- Fixed `publish-release` runtime-version validation for SCM-derived packages.
  Publish now creates the annotated tag locally before importing the package,
  pushes only after the final version matches, and removes that exact unpushed
  tag on mismatch while retaining ambiguous push failures for inspection.
  Canonical and rendered-helper tests cover tag-derived resolution and
  mismatch rollback.
- Fixed `publish-release` prep branch selection so a clean current feature
  branch that contains the latest default-branch history is reused for the
  changelog commit and PR instead of being rejected or wrapped in a second
  release branch. Prep from the clean synced default branch still creates
  `release/<tag>`, while tag publication remains restricted to the clean synced
  default branch. Canonical and generated helpers now fail before changelog
  mutation when the release payload is empty, feature/default history has
  diverged, or the remote feature branch cannot be fast-forwarded. Exact remote
  head destinations and remote-tracking refreshes prevent ref-like branch names
  from creating tags and prevent stale fetch configuration from authorizing a
  tag on outdated default-branch history.
- Unified project-spec management across ordinary sessions, Implement,
  and Agentic SDLC. The v2 owner contract separates requirement state, design
  readiness, and delivery; publishes both documents with Git/file-digest
  compare-and-set and split-write rollback; and records implementation and
  verification evidence independently. Direct root prompts now receive
  statement-level classification guidance from metadata-only intake, while
  workers inherit the accepted intent/spec receipt and return typed
  `spec_gaps` instead of reclassifying intent or editing specs. Concurrent
  intake for one turn is serialized, gap text is sensitive-screened, and worker
  path inventories disable rename folding so moving a protected spec cannot
  hide its source. Paired publication now holds no-follow project/docs
  descriptors, checks Git and document state at each replacement boundary,
  uses guarded rollback, and serializes owner-aware readers. SessionStart
  observes actual document markers through bounded no-follow regular-file reads
  and no longer emits `ADVISORY_UNAVAILABLE` because a private `lifecycle.json`
  is absent. Project-spec PreToolUse,
  PostToolUse, and Stop registrations are retired; hook failures remain
  nonblocking. Canonical v1, Implement v1, and Agentic SDLC v1 pairs
  upgrade only through explicit migration, with no normal-path compatibility
  parser. Dedicated CI covers the canonical owner, transaction and hook paths,
  Task planning/resume, SDLC prompt/start/hook/execution paths, installer
  retirement, and project-instruction generation/retention.
- Made historical project lifecycle phase state fully advisory. Ordinary hooks
  now emit bounded context only and never deny tools, continue Stop, or gate a
  session. Implement owns its prompt-impact schemas and no longer has a
  lifecycle authorization bridge, project-agent dispatch receipt, terminal
  seal, reload gate, or runtime contract-delta overlay. Agentic SDLC likewise
  excludes historical phase state and project-instruction lifecycle from its
  golden path, while both workflows require the canonical v2 spec pair before
  spec-dependent planning or dispatch and use general `align` before commit.
  Explicit project-instruction mutation retains its own ownership,
  concurrency, recovery, and verification safety.
  The retired transition API is removed from both the CLI and importable
  library, the real SessionStart path reaches the canonical bounded retention
  classifier with an `unsafe` fallback and pre/post identity-and-digest proof
  of its owner-controlled package tree; it executes only the snapshotted bytes
  from an owner-only temporary tree. Project-instruction steering requires an
  explicit current-user request, the orphaned Task receipt validator is
  removed, the transient Task worker commit context uses `scope_cwd` under a
  hard-cut v2 schema, ordinary `$commit` no longer waits for a lifecycle seal
  or waiver, and stateful skill contracts expose their required structural
  boundaries.
- Fixed a same-session lifecycle coordinator deadlock during canonical
  project-instruction render and seal verification. Nested renderer and verifier
  subprocesses now inherit and validate the parent coordinator's already-held
  workspace/session lock descriptors, while direct commands still acquire the
  same locks normally. This preserves session serialization and maintenance
  exclusion without waiting for the parent's bounded subprocess timeout.
- Removed the count-based cross-session project-spec lifecycle audit that made
  normal `SessionStart` context report a false failure after 128 private
  records. Hook context is now current-session only. Owner-private maintenance
  keeps terminal records for 30 days, expires abandoned resumable records after
  90 days, and uses 1 GiB/768 MiB allocated-storage hysteresis without an
  archive. Stable workspace/session locks, canonical ownership-registry
  classification, non-authoritative activity, bounded cursor state, fsynced
  rename journals, generation-plus-canonical-digest drift restoration, strict
  status validation, root-cursor rotation across inactive workspaces,
  complete-aggregate pressure admission, rotating journal recovery, and
  directory-FD no-follow deletion protect active, `seal-armed`,
  pending, legacy-required, missing sealed final state, malformed, linked, and
  cross-device evidence. Staged bytes are counted once. Maintenance status remains
  private and never gates the current implementation. Source verification is
  separate from installation, restart, and fresh-session activation.
- Fixed redundant project `AGENTS.md` adoption prompts in new Codex sessions.
  Inspection and apply now carry exact managed-region authority through a
  locked, monotonic workspace-private registry with durable retirement
  tombstones. The lock spans preflight through target/state publication and
  recovery release, preventing stale active writers from following
  retirement. A missing subject can bootstrap once only from unanimous exact
  active sealed history. First use atomically publishes a complete
  generation-zero registry root; failed, empty, damaged, retired, mismatched,
  or ambiguous bootstrap evidence publishes a blocked subject generation that
  cannot be retried after evidence removal and is superseded only by exact
  adoption. Initialized-but-missing, unsafe, or malformed registry state never
  falls back. A completed apply interrupted before registry publication is
  recorded as a pending generation bound to its exact receipt and state digest,
  preserving original-writer recovery without granting observers authority.
  The verified exact-target receipt is imported into the current private
  bundle, while discovery and marker presence remain non-authoritative. Source
  verification remains separate from installation and fresh-session
  activation.
- Fixed exact read-only Atlassian Rovo calls being denied as ambiguous project
  effects before connector authentication or page access could run. The
  lifecycle hook now recognizes only the reviewed provider-scoped canonical
  read names in both PreToolUse and PostToolUse; reserved provider families
  cannot fall through on read-like methods, and writes, unknown or drifted
  names, browser-control tools, and arbitrary code remain fail-closed.
  Connector-owned authentication/default-browser redirects stay under
  connector and workspace policy. This tranche is source-only; installed
  parity, restart, fresh-session behavior, and live page access remain separate
  validation gates.
- Fixed resolved remediation sessions so a later bare `$troubleshoot` keeps the
  saved profile and admits discovery instead of preemptively creating a fresh
  tranche and denying every tool. Explicit profile changes preserve the
  resolved marker through the profile-only handshake; post-exhaustion behavior
  stays fail-closed. Pending repair now requires an update for an existing
  task-state file, permits add only when the file is absent, and rejects delete,
  delete/add replacement, shell rewrites, and unrelated tools.
- Fixed lifecycle coordinator guidance that advertised a repo-relative checkout
  helper rejected by the installed hook. Workflow examples now require literal
  absolute trusted Python and installed-helper paths, and malformed-command
  feedback distinguishes that trust boundary from project-instructions inspect
  bundle flags without weakening coordinator validation.
- Fixed prompt-session intake so an active Implement or Agentic SDLC
  objective can no longer bind an unrelated fresh Codex session. Capture now
  requires an exact init or run invocation in that same session; registry
  entries retain objective identity and writer provenance without acting as a
  workflow selector. Direct unbound prompts remain capture-inert, and focused
  regressions cover both workflow owners.
- Fixed `commit-push` under an active selected-project lifecycle. Exact safe
  Git queries are now read-only, while a fixed-network `origin` query,
  constrained current-branch tracking fetch, and non-force same-branch push
  are explicit epoch-neutral Git control-plane effects. Alternate remotes,
  unsafe or multiple transports, active pre-push or reference-transaction
  hooks, force/delete/mirror/tag/wildcard shapes, extra refspecs, and
  composition stay fail-closed. Dirty publication now reuses the claim-bound
  commit transaction instead of raw staging and commit; source verification
  remains separate from installation, restart, fresh-session behavior, and
  live publication.
- Fixed project-instruction decision revision after an earlier current-session
  render. Rendering now rejects target-inapplicable dispositions before
  publishing private evidence and atomically replaces changed private rules
  only under a nonblocking private-bundle lock and after the final replacement
  boundary revalidates both canonical state and rules predecessors. Interrupted
  matching-state I/O publication returns the distinct exact-rerun result
  `RENDER_STATE_PUBLICATION_INCOMPLETE`; an equal-bytes retry re-syncs the
  private parent directory when replacement completed before that durability
  boundary, while generic unsafe ownership remains terminal. Missing,
  ownership-mismatched, unsafe, hard-linked, or concurrently changing
  predecessors remain blocked. This removes the owned empty-render deadlock
  without weakening lifecycle hooks or deleting retained session evidence.
- Fixed ordinary `$troubleshoot` sensitive-report handling so Stop records a
  terminal `sensitive_detected` disposition and emits one generic warning
  instead of prompting the model for a second report. Report-obligation v3
  removes correction counters and later tool denial, validates local evidence
  against the full resolved Git repository root, and accepts contained
  relative, native absolute, home-relative, and strict local `file:` targets
  while keeping format-only defects advisory and escape or sensitive content
  terminal. It parses balanced Markdown destinations, rejects ambiguous or
  renderer-active link syntax, independently scans decoded targets for
  sensitive values, and normalizes contained exhausted-fallback references
  without truncating markup. It redacts unsafe values and fails old active
  state to a fresh session, and keeps shared Stop peers running while preserving
  first-terminal precedence and surfacing finalization failures generically.
  Activation now has a schema/status-only preflight that preserves known v1/v2
  terminal history while rejecting active or ambiguous legacy state, plus a
  provenance-preserving targeted skill backup/sync path. Exhausted-budget
  correction behavior is unchanged.
- Restored the canonical Agentic SDLC phase-description prefix, aligned every
  phase with `maintain-project-specs` as the single spec owner, restored the
  required project-instructions workflow step, made authoring templates
  Markdownlint-safe, corrected requirements-adapter safety wording, and added
  real-source catalog and workflow ownership regressions.
- Replaced the generated Implement pending-change dump with a concise
  human `Show Lane Status` task and hard-cut `lane-report-v2` machine view.
  Status now reports only persistent-lane generations, current or latest
  task/worker/wave progress, current and remaining steps, and the next public
  action. It uses two matching bounded observations with one retry, never
  computes or exposes changed-file data, and avoids workspace locks,
  lease-resource inspection, checkpointing, integration, and metadata writes.
  The exact previous four-task workspace shape migrates explicitly; all older
  or altered shapes remain tampered.
- Fixed project-contract recovery after a Implement worker commit. The
  canonical lifecycle library now accepts the hook-owned
  `task-worker-delegated` waiver and lets a later prompt reopen normal planning,
  matching the state already produced and validated by the installed hook.
- Fixed the Implement aggregate verifier's per-suite timeout so the
  measured full wave and linked-worktree crash matrix completes within its
  bounded validation window instead of being reported as a false timeout.
- Fixed project-instruction terminal sealing after another authorized workflow
  refreshed only the portable marker projection. A stale active receipt may be
  re-adopted only with explicit approval of the exact current target digest and
  unchanged project, Git root, scope, target path, and managed-body identity;
  subject drift, body drift, and missing or stale approval remain blocked.
- Fixed final Implement cleanup after a sealed terminal lifecycle commit
  carries the validated requirements, design, or project-instruction overlay.
  Prompt-impact settlement now accepts that exact journal-bound direct child in
  addition to the ordinary coordinator documentation commit; unrelated or
  unsealed promoted spec drift remains blocked. The final-wave settlement also
  accepts the same revision and intent when its immutable impact still records
  the original request as `replan_required`, because no remaining wave exists;
  non-final material impact continues to require replanning. Replay also
  recognizes the exact partially published state where the new impact receipt
  is current but its plan-basis binding is stale.
- Fixed Implement correction-contract preparation under an active
  project lifecycle. A new hidden, journaled `coordinator-stage` transition
  admits only the complete canonical requirements/design pair in the exact
  registered integration worktree, and the existing coordinator commit owner
  now creates or replays one clean direct-child prepared-contract commit after
  current spec validation and project-instruction rendering. The lifecycle
  hook authenticates both transitions during reconciliation while continuing
  to deny direct staging, direct commits, partial specs, extra paths, stale
  worktrees, and lookalike helpers.
- Fixed Implement resume deadlock when a resource-free `wave-prepare`
  publishes newer prompt-impact evidence that invalidates its plan. Resume now
  detects the exact stale impact, retires only a no-effect prepare intent with
  no worktree, assignment, or pending Git journal, and routes to a fresh
  digest-bound `wave-replan`; partial-resource states remain retained.
- Fixed the project-contract lifecycle false-positive on validated task-owned
  temporary cleanup. The exact literal
  `find /tmp/<task-owned-tree> -depth -delete` form now reports its sole
  system-temp descendant as a recursive external target, while temporary roots,
  project or control-plane coverage, symlinks, dynamic paths, globs, multiple
  roots, and alternate `find` actions remain fail-closed. Managed instructions
  now require submitting the resolved literal so they match the hook parser;
  independent destructive-action policy still owns deletion approval.
- Fixed project-contract terminal decision recovery so an apply command that
  returns without independently verified final state conservatively invalidates
  the plan, advances the write epoch, and reopens reconciliation. The
  current-session decision can then be corrected and replanned instead of
  remaining irrecoverably stuck in `planned`.
- Fixed Implement promotion-pending resource recovery so a missing
  registered integration checkout can be safely rehydrated when immutable task
  history contains both merged corrections and superseded no-op predecessors.
  Every active or failed non-superseded task state still blocks recovery.
- Fixed Implement source integration after combined review requests
  changes. The exact rejected two-parent candidate is now digest-bound to the
  blocking findings, archived behind compare-and-set proof, and released
  through an interruption-safe private journal before the lane becomes
  correction-ready; the source branch remains unchanged. The same explicit
  integration workflow owns the serial correction continuation and repeats all
  validation and review gates. Wave guidance now treats shared semantic
  invariants, not only changed paths, as serialization boundaries. Lifecycle
  authorization now also accepts the sole safe resume-controlled `wave-plan`
  form only when its private token and capacity exactly match the active
  mode-0600 resume journal. Resume also detects a changed resource-free task
  contract and forces `wave-replan` before creating integration or worker
  resources. A hidden atomic sequential-worker path now launches fresh
  ephemeral `codex exec` inside `task-arm` or `task-rearm`, preserving managed
  worktree visibility across host process-lifetime boundaries without
  reconstructing resources or transferring work to the coordinator. Resume
  now also routes hard worker-guard outcomes directly to confirmed recovery
  instead of waiting for a fresh final heartbeat to become stale. The matching
  hidden atomic `run-resume` recovery launch preserves the exact recovery cwd
  and fresh-session ownership across the same host process-lifetime boundary.
  Atomic normal launches now pin medium reasoning effort and recovery-only
  launches pin low effort so a single worker turn cannot consume the hard
  heartbeat-staleness lease and cause a false recovery loop.
  Review rejection now also records an owner-only receipt for the exact
  rejected candidate, findings digest, and unchanged source/lane heads. Its
  completed-follow-up checkpoint may reopen only the current zero-write
  `non-project` promotion waiver for normal reconciliation, preventing the
  documented same-invocation correction from deadlocking in terminal waived
  lifecycle state. The Worktree owner can idempotently re-read an already
  terminal rejection while that correction has only a pending generation
  checkpoint, allowing interrupted receipt publication to recover without
  advancing integration or changing either head.
  A sequential child exit now succeeds only when the assignment's exact
  immutable result exists, preventing a start-only or recovery-only exit from
  being misreported as completed work.
  Worker-result publication now accepts only canonical `committed` or
  `REPLAN_REQUIRED` status. Exact pre-fix `COMPLETED` evidence already retained
  in a blocked failed state has a bounded strict migration after all commit,
  tree, claim, digest, and evidence checks pass; new publication fails fast.
  Worker-watch output now identifies the bounded changed and violating paths
  needed for an evidence-based claim correction without exposing file bodies.
  Recovery of such dirty scope expansion is now reporting-only and supplies no
  commit authorization, allowing a fresh worker to publish terminal
  `REPLAN_REQUIRED` evidence without silently discarding or adopting the dirt.
- Fixed Implement promotion after an adopted selected-lane contract was
  legitimately reconciled by the one claim-bound final coordinator commit.
  Resume now recognizes the exact unchanged lane overlay through its immutable
  adoption ancestry, promotion clears it for fast-forward, and failed promotion
  restores the original adopted bytes rather than the newer reconciled tip.
  Cleanup now settles the advanced spec impact before deleting the promoted
  integration. Recovery and completion recognize a completed promotion journal
  as historical only when its exact done wave and promoted ancestry precede the
  active wave. An interrupted post-fast-forward replay may defer stale spec-
  impact rejection only when the clean selected lane exactly equals the sealed
  integration target; cleanup still performs exact reconciliation.
  Unrelated or materially plan-changing drift stays blocked.
- Fixed Implement lifecycle authorization after worker integration. The
  coordinator can now validate its documented requirements, design, README,
  and changelog reconciliation at the sealed `promotion_pending` head, while
  product edits, untracked or deleted files, symlinks, and head drift remain
  rejected. A journaled private `coordinator-commit` now stages and creates the
  single claim-bound direct-child documentation commit, closing the same
  selected-lifecycle hook boundary without permitting raw Git mutation.
- Fixed Implement correction recovery for terminal
  `REPLAN_REQUIRED` results. Resume now accepts and replays the immutable
  terminal result idempotently; an exact clean no-op failed task can be
  retained as first-class `superseded` history, have only its proven worker
  resource cleaned, and be followed by a corrected immutable assignment.
  Exact tracked dirty evidence at the base can now be quarantined behind a
  compare-and-set internal ref, tree-byte/path/parent verified on replay, and
  restored by exact path before correction; the ref survives promotion and is
  deleted only by successful cleanup. Untracked, committed, mismatched, or
  unverifiable dirt remains blocked.
- Fixed Implement worker-result completion in two related failure
  boundaries: commands without a `--json` option no longer crash during common
  output emission after publication, and `changed_paths` are now canonicalized
  as a sorted unique set so claim-order output cannot be misclassified as a
  scope expansion. An exact digest-and-commit-bound retry can recover only the
  prior ordering-only false-rejection state without rewriting private run data.
- Fixed retained Implement current-v7 workers becoming unreadable when
  canonical worker guardrail wording grew after successful `task-start`.
  Unstarted assignments still require current guardrails; already-started
  assignments remain bound to their exact accepted digest and receive current
  recovery, commit, and result-publication contexts without private-state
  rewriting or an older-schema compatibility path.
- Fixed Implement delegated commits failing when a worker's canonical
  Python version differed from the lifecycle hook runtime. Hook and adapter
  trust now accept only the hook interpreter or an exact PATH-canonical
  `python3`/`python3.N`, while retaining exact helper, digest, action, evidence,
  repository, and owner checks. `task-start` and base-state `task-recover` now
  return a transient canonical commit context with exact prepare argv and the
  raw worker session; the separately named session fingerprint remains
  persisted evidence and can no longer be mistaken for `--session-id`.
- Fixed worker-result publication by returning an exact transient private
  result path and explicit external publication working directory, preventing
  selected-project lifecycle misclassification.
- Renamed the worker-facing task-arm and task-rearm deadline output to the
  canonical `start_lease` consumed by `task-start`, removing the ambiguous
  internal `dispatched_at` name.
- Added exact assignment-derived start and recovery contexts with canonical
  cwd and argv, preventing coordinator path transcription from launching a
  worker in a visually similar but nonexistent private checkout.
- Added a claim-bound worker-result publisher that validates the complete draft,
  computes the canonical final digest, and atomically publishes the immutable
  result from its private external working directory.
- Fixed explicit Implement `run` failing after a package-manager Python
  upgrade removed the resolved interpreter recorded in the generated VS Code
  workspace. The exact stale-launcher failure now refreshes only that generated
  file through canonical workspace initialization and revalidates the complete
  workspace; all other mismatches and non-mutating `workspace reuse` remain
  fail-closed.

### Added (continued)

- Added `config-claude` for native personal setup, patch-only reconciliation,
  private missing-settings recovery, restricted roles and selected MCP
  integrations. Reused shared hook ownership and added both-host metadata,
  deterministic tests and evaluation cases.
- Added recursive, override-aware Claude user-role candidates to shared
  context hooks, preserving Codex behavior and separating tool restrictions
  from inherited hook effects.

- Added Codex and Claude native plugin manifests with Git-root marketplaces,
  retaining the flat 70-skill catalog; documented native CLI and npx routes.
- Added shared host runtime, isolated cross-agent installation tests, and a
  native Codex/Claude trigger and baseline-quality evaluation runner.

- Added the implicitly invokable `ai-agent-design` skill for provider-neutral
  production agent-subsystem design. It classifies deterministic code, direct
  calls, deterministic AI workflows, and agents; applies bounded single- and
  multi-agent patterns; defines typed task, tool, context, memory, authority,
  durability, security, evaluation, observability, and governance contracts;
  and uses `ai-stack` for workload-driven technology selection without taking
  implementation authority. Whole-product work now follows the non-recursive
  `design` to `ai-agent-design` to `ai-stack` ownership chain.
- Added canonical `evals/trigger-prompts.csv` coverage to all 70 source-owned
  skills, migrated legacy Markdown trigger authorities, and retained detailed
  workflow or output-quality scenarios as supplemental cases where needed.
  Invocation policy and workflow behavior are unchanged.
- Added crash-safe Implement `run-summary-v1` completion evidence with
  immutable replay, evidence-backed source movement, full-repository and scoped
  Git file/line/binary statistics, queue status, exact integration readiness,
  and sanitized structured next actions. The generated workspace now labels
  `CODE — MANAGED PERSISTENT LANE` explicitly and provides a manual read-only
  lane-status report without adding a sixth public action or hook privilege.
- Added fail-closed generated-workspace classification. `workspace init` and
  `run` migrate only the exact previous shape; non-mutating `workspace reuse`
  requests an upgrade, and forged helpers, arguments, folders, or tasks fail
  before lane creation, refresh, chmod, or other mutation.
- Added authoritative idempotent resume control for long-running Task
  Implementer runs. Repeating `run` now audits coordinator-v7, every indexed
  wave/task/immutable artifact, Git and Worktree identity, the exact generation
  lease, and lifecycle binding before returning one execute, wait,
  stop-confirmation, blocked, or complete outcome. Private
  `resume-control-v1` journals one digest-bound transition and fences stale or
  concurrent execution. It stores canonical transition arguments, binds
  capacity, task, evidence, stop authority, and final alignment, and completes
  effect/state/projection phases without repeating an already-applied mutation;
  the first controlled transition bootstraps the sidecar under both owning
  locks, every successful transition returns the next authoritative resume
  plan/token, and current journal-less v7 runs adopt only at validated
  stable boundaries. Machine state now owns effective execution status after
  coordinator creation, handoff is a CAS-protected human projection, atomic
  private writes sync their parent directories, and terminal handoff/queue
  publication follows proven external generation release and local interop
  reconciliation. Promotion-review corrections stage immutable,
  digest-addressed, resume-epoch-bound `pending-plan-v1` bytes before
  coordinator or wave publication, so retries continue from staged bytes
  instead of consuming a changed handoff task definition.
  Handoff projection now keeps unpromoted committed or merged tasks in the
  accepted `in_progress` vocabulary until promotion. A hidden, caller-digest-
  bound current-v7 recovery journals and rewrites only the proven historical
  `committed` projection so an affected retained run can repeat normal resume
  without accepting a second handoff status or changing machine state.
  Coordinator-v1 through v6 remain unsupported and no public resume action or
  flag was added.
- Raised the Implement lightweight verifier's bounded per-suite default
  from 300 to 600 seconds so the full disposable linked-worktree interruption
  suite is not falsely reported as timed out.
- Added a fail-closed Implement correction transition for blockers found
  by combined review before wave promotion. An exact clean
  `promotion_pending` integration can append one independent worker-owned
  correction round without advancing the persistent lane, rewriting prior
  tasks, or discarding their commits. New workers branch from the sealed
  integrated head, historical assignments remain bound to their own task-plane
  bases, future-work dependencies are rejected, generation claims extend
  before state, and the whole corrected wave must repeat combined validation
  and review before one fast-forward promotion. Its rendered project contract
  carries to the correction base only when the authoritative receipt differs
  solely by an ancestral Git head and all spec, traceability, project,
  validator, and instruction identities remain exact.
- Added owner-validated prompt-revision impact evidence for Implement
  and Agentic SDLC. Existing exact-byte and normalized-intent digests continue
  to detect editable prompt changes without a self-hash header; a shared pure
  validator now requires one bounded disposition for every extracted statement
  occurrence, reparses current requirements and design mappings, and derives
  retain versus replan. Both workflows publish append-only private attempts,
  serialize publication, compare-check ledger replacement, preserve and skip
  crash-orphaned attempts, gate steering settlement and execution transitions,
  separate the latest settled revision from the execution plan basis, and
  require a distinct plan identity for material forward reconciliation. They
  preserve terminal history without fabricated evidence and expose only a
  sanitized public impact classification. Matching spec bytes or an
  unsubstantiated `no_effect` label no longer unlocks progression.
- Added evidence-preserving recovery for Implement active-wave paths
  that disappear while their Worktree lease and locked Git registrations
  remain. A confirmed-stopped internal coordinator action now verifies the
  exact active generation, resource tuple, branch and registered head,
  administrative HEAD, clean index, and contract/base ancestry before using
  Git's locked-worktree rehydration form; it journals and revalidates the
  checkout, keeps the lease `present`, reports lost filesystem-only state, and
  leaves task and promotion state unchanged for normal fresh-session
  `task-recover`. Promotion-pending integration checkouts can now be restored
  only at the recorded integrated head so combined validation can resume
  without reconstructing refs or inferring promotion. Staged state, index
  locks, broken paths, branch drift, and ambiguous registrations fail closed.
  Worktree anchor discovery now skips
  unrelated missing registrations before strictly resolving the current
  managed checkout. The lifecycle bridge also attests exact active worker
  commit transactions against the worker root when the hook is selected on
  the outer lane. It now carries the command-derived worker session validated
  by the Task adapter instead of requiring the nested command to equal the
  outer lifecycle payload session, without admitting raw Git, future batches,
  mismatched sessions, or sibling roots.
- Added a fail-closed Implement lifecycle adapter for the active
  prepared integration checkout. The Task helper now attests the exact run,
  wave, clean Git identity, selected project, co-located
  project-instructions helper, command digest, and run-owned evidence paths;
  the lifecycle hook independently rebinds that evidence to its selected lane
  and records a successful first `wave-plan` checkpoint before dispatch.
  The prepared-wave exception admits only inspect and render during
  reconciliation; apply and verify retain the ordinary terminal seal path.
  Exact integration identity permits either a clean checkout or only the
  selected-project requirements and design staged, while every unstaged,
  untracked, deleted, symlinked, sibling, or other staged path fails closed.
  Arbitrary bundles, helpers, projects, flags, stale worktrees, and failed
  commands remain denied. The bridge is automatic and requires no receipt
  copying or user-managed lifecycle IDs. Its hook-only authorization command
  is parsed outside discoverable helper subcommands, so CLI help exposes
  neither the private action nor its flags.
- Added `$implement workspace reuse [project-folder]` as an explicit
  existing-only reopen path. It resolves the same workspace from the primary
  source project or owning managed lane, validates the generated VS Code
  workspace, exact caller root, existing source ref, and authoritative live
  lane identity, tolerates dirty or active live state without claiming
  readiness, rejects unrelated worktree aliases, and never refreshes, repairs,
  checkpoints, migrates, queues, runs, integrates, removes, or creates state.
  Missing, unsafe, removed, or mismatched state fails closed, while editor
  launch failures remain non-fatal after validation.
- Added a built-in Implement pre-run checkpoint for resource-free
  persistent lanes. `run` now compiles planned claims, reserves the exact tree
  and path digest, pauses dirty candidates for complete review, claims every
  changed path, and uses a review-token-bound Worktree transaction to run
  repository-root `git add -A`, normal hooks, and one fixed
  direct-child checkpoint before opening the generation. Root, selected-project,
  and sibling-project changes stay coherent; clean lanes remain commit-free;
  the primary checkout stays untouched; and the resulting head becomes the
  lane, lease, interop, coordinator, and first-wave baseline. Private journals
  and compact run receipts recover exact staged or post-commit interruption
  windows without duplicate history, while conflicts, Git operations,
  gitlinks, tracked symlinks, hook-modified trees pending explicit review, and
  dirt after generation open fail closed without reset, stash, clean, amend,
  or unstage behavior. Hook-modified commits rotate the review token and cannot
  be adopted by a blind retry.
- Added a one-command, whole-repository `$commit` transaction for monorepos.
  A leading `$commit` or bounded leading directive such as `run`, `apply`, or
  `execute $commit` now mints a one-shot private authorization, while casual
  mentions, questions, quotations, and help remain inert;
  the digest-pinned helper previews repo-root `git add -A` in a temporary index,
  binds the reviewed tree to a durable claim, revalidates drift under a shared
  repository lock, runs normal commit hooks, and proves the exact direct-child
  tree and clean result. Raw Git mutation remains denied, active Agentic SDLC
  keeps `sdlc-commit` ownership, Worktree preparations share the repository
  lock, Task workers receive assignment/session-bound commit authorization,
  and dirty Implement sources receive an explicit `$commit` handoff
  instead of auto-commit or project-scoped staging. Hook-modified direct-child
  commits now stay review-required until an exact private review transition
  acknowledges the inspected commit and tree; failed hooks that create no
  commit become stale for a fresh explicit retry. Fresh invocations reconcile
  exact post-commit crash windows without duplicating history; merge commits
  and malformed Worktree ownership or coordination records fail closed. A
  successful prepare remains bound after its one-shot authorization is
  consumed, so PostToolUse does not incorrectly reopen lifecycle evidence.
  Exact-child crash recovery now revalidates live Implement worker
  ownership before completing a delegated claim. Caller-provided Git
  environment that can reshape repository discovery, worktree/common-dir,
  object storage, command configuration, or the real index now fails before
  authorization or mutation; contradictory explicit origin markers are inert.
- Made `troubleshoot` evidence-intensive and completion-gated. It now discovers
  the deployed stack and compares it with official vendor architecture, verifies
  every component and dependency, correlates bounded logs across component,
  application, orchestrator, systemd, OS, kernel, network, storage, GPU, and
  hardware layers, performs real code-path debugging, and uses one canonical
  report with seven enforced `PASS`/`FAIL`/`UNKNOWN` criteria. Added Slurm,
  Soperator, Kubernetes, Nebius, Linux, network, storage, GPU, and code-debugging
  playbooks plus healthy-status/log-revealed-cause evaluation scenarios.
  Structured `PASS` rows now require affirmative verified evidence and an exact
  no-gap sentinel, and a valid report is finalized before any later terminal
  Stop peer returns so report obligations cannot leak into subsequent turns.
  Reports now bind conclusions to explicit included/excluded boundaries,
  exercised paths, and incident-window endpoints; component proof names DNS and
  restart history; and the Stop validator requires each canonical log layer
  exactly once, in order, with a canonical coverage status. Evidence-bearing
  table cells and `PASS:` detail are validated independently so neighboring
  prose cannot make a placeholder satisfy the gate.
- Added the internal explicit-only `prompt-session-intake` owner and its
  non-blocking `UserPromptSubmit` capture hook for sessions explicitly bound to
  Implement or Agentic SDLC. Every direct prompt continues to the
  current agent; safe input records only metadata-only event-v2 session/turn
  provenance and never the submitted prompt body, while
  secrets, stale writer provenance, ambiguity, conflicts, unsafe state, and
  internal capture failures skip persistence without stopping delivery. The
  staged/accepted/consumed sidecar records merge/no-op/sensitive and routes only
  an agent-selected durable project-intent projection through prompt-only CAS
  adapters. Mixed execution/conversation wrappers are excluded, project-contract
  command examples remain eligible, and every merge marker binds both operation
  ID and accepted projection digest. Exact retries and byte-identical
  projections do not append twice; distinct concurrent same-base updates keep
  one winner without auto-rebase. Event-v1 journals remain inert. Capture never
  starts or resumes a workflow. Task primary and manifest-proven lane paths
  share one logical objective; unrelated projects remain capture-ineligible.
  Captured or manual prompt edits remain inert until explicit `run`.
  Prompt-session cleanup always passes
  the shared Stop arbiter and best-effort releases writer provenance without
  adding a second registered Stop hook. Its one-shot reason digest still
  excludes an exact peer-generated Stop continuation without relying on an
  undocumented prompt-origin field.
- Added the implicit `maintain-project-specs` skill as the single canonical
  requirements/design owner for ordinary projects, Implement, and
  Agentic SDLC. It provides stable-ID managed regions, shared v3 receipts,
  committed project opt-out, exact-scope lifecycle state, journaled paired
  migration and recovery for both former formats, pre-implementation rule
  rendering, deferred project `AGENTS.md` sealing, multi-edit-safe
  reconciliation, and focused owner/hook tests. Its new hook bundle adds
  SessionStart, UserPromptSubmit, PreToolUse, and PostToolUse guardrails plus a
  shared single-Stop arbiter; installer registration migrates only the two
  superseded Stop owners while preserving unrelated entries.
- Hardened the new project-contract path so only an exact committed policy can
  disable it, private lifecycle transitions use owner-only compare-and-swap state,
  rendered rules and final project instructions are reverified by their
  authoritative owner, and direct or misleading coordinator bypasses fail
  closed. Paired migration atomically publishes a complete recovery transaction
  outside Git and validates exact evidence without consuming backups during
  rollback. Stop arbitration stays within its outer timeout and combines every
  initial continuation unless a terminal result takes precedence. Task
  Implementer no longer fabricates an owner receipt for historical commit
  inspection. Valid non-Git directories now remain outside the managed project
  lifecycle instead of being globally denied, while a broken Git marker still
  fails closed. Planned and implementation lifecycle states now require a
  verified project-instructions render receipt, interrupted transaction cleanup
  retires atomically and is recoverable on the next locked invocation, and
  environment-sensitive Git/ripgrep reads require explicit helper-disabling
  arguments before the hook classifies them as non-material.
- Repaired project-contract bootstrap and command classification. Installed
  hooks now trust non-symlinked coordinators from canonical
  `~/.agents/skills`, ordinary reads and read-only shell composition no longer
  depend on a fixed system-owned executable allowlist, and quoted writer names
  or shell-control text remain search data. Proven fixed effects wholly outside
  the selected project now pass through epoch-neutral, while mixed, dynamic,
  ambiguous, and authoritative control-plane effects stay fail-closed. Exact
  canonical-spec intent-to-add, current-session task/runtime/decision inputs,
  and numeric mode-`0600` normalization break bounded bootstrap cycles without
  allowing general staging, permission, hard-link alias, or private-state
  mutation. Multi-destination directory creation, explicit target-directory
  options, hard-link sources, and tree moves retain every relevant effect
  target. Owner
  validation can atomically write its mode-`0600` receipt only at the exact
  hook-bound session path without shell redirection, and opaque turn tokens let
  agents run verified lifecycle transitions without access to raw hook turn
  identifiers. Explicit selected-project writers, cross-session paths, and
  unsafe helper options remain phase-gated.
- Added the implicit `ai-stack` skill for effective, efficient AI technology
  selection with explicit evidence classification across model providers,
  PyTorch training, inference, agent frameworks and durability, MCP/A2A
  interoperability, retrieval, evaluation, safety, and operations. The dated
  baseline uses explicit switch conditions, exact protocol and compatibility
  records, official-source verification, and logical-only implementation
  handoffs; adjacent `app-stack`, `design`, and `research` skills now route
  AI-specific decisions to it.
- Added Prompt Durability v2 to Implement and Agentic SDLC. Managed
  prompts now require only generated metadata plus a meaningful Ask; optional
  and custom sections feed a coordinator-owned requirements compiler with
  selective stable clarifications. Generated `00-START-HERE.md` hubs and
  default New Prompt tasks replace manual cloning. Exact raw and normalized
  intent digests distinguish formatting from work, completed edits create
  linked fresh-objective runs, and explicit cross-prompt run requests persist
  in exact-byte and intent-drift-checked FIFO queues that activate after
  authoritative resource release and recover interrupted dequeue. Fenced-code
  indentation remains semantic, lineage and immutable snapshots are
  integrity-checked, and ready refinement state must match the exact compiled
  requirements contract before planning. Prompt-v1 execution is a hard cut
  with read-only history and no migration. The disposable Implement
  live-test prompt renderer now accepts only the same v2 managed frontmatter.
  Fence-aware parsing keeps Markdown examples inside Ask, revision and
  refinement writes recover at an explicit manifest/binding commit point, and
  execution coordinator v7 binds every plan to the exact accepted prompt
  revision and intent before resources can be prepared.
- Added the explicit-only `scaffold-project` composition skill for approved
  greenfield and additive brownfield repositories. It models logical
  capabilities, materialization units, runtime units, external services, and
  one content owner per path; gathers exact private specialist candidates;
  finalizes a closed canonical JSON plan with content-addressed payloads and
  target preconditions; and applies an approved digest through a guarded
  POSIX executor with all-path preflight, no-follow writes, private backups,
  crash-safe journaling, created-directory identity binding, internal-bundle
  symlink rejection, graph-to-operation ownership enforcement, unresolved
  placeholder rejection, positive owner artifact contracts, runtime-authority
  Unicode normalization, additive suffix-only brownfield merges, drift
  detection, target-root compare-and-swap checks, retained-descriptor
  greenfield roots with platform-native atomic no-replace publication,
  per-operation architecture-source revalidation, bundle-wide apply locking,
  exact in-memory use of the approved manifest, finalized action/payload
  relation checks, apply-time semantic-merge revalidation, case-folded VCS
  control-path rejection, architecture-source/output separation, unique
  semantic-merge marker identities, structured filesystem failures, and
  idempotent resume. It never
  deletes files, runs native generators, installs dependencies, initializes
  Git, provisions, deploys, publishes, or enters Agentic SDLC.
- Added the implicit `frontend-project` specialist for standalone or
  coordinated-candidate React, TypeScript, and Vite scaffolding, with
  deterministic repo-owned templates, strict TypeScript, Vitest/Testing
  Library coverage, context-safe display-name rendering, explicit
  compatible-version inputs, and no dependency installation or lockfile
  fabrication.
- Added the implicit `container` specialist for OCI image and runtime
  engineering from repository source through a validated local artifact and
  structured deployment handoff. It covers Dockerfile/Containerfile,
  BuildKit/buildx, Compose including approved single-host production profiles,
  non-root and read-only hardening, signals, health, storage, networking,
  multi-platform and GPU evidence, troubleshooting, and SBOM/provenance/
  vulnerability/signing requirements. Docker-first audit and smoke helpers are
  offline or isolated by default, redact values, bound output and resources,
  verify task ownership before cleanup, and require explicit opt-in for builds,
  runtime tests, network access, and supply-chain tooling. The retained typed
  Python and React/Vite renderer still rejects instruction injection, requires
  deterministic dependency and setuptools-scm version identity, and keeps its
  local Compose validator fail-closed. Registry publication and signing actions
  remain with `publish-image`, workflow YAML with `github-workflows`, and
  Kubernetes resources with `helmchart`.
- Added the explicit-only shared `project-agent-instructions` skill. After
  owner-validated requirements and design, it uses deterministic
  inspect/apply/verify state to decide whether the exact selected project needs
  a concise `AGENTS.md`. It preserves human-owned and override files, records
  private evidence, uses guarded filesystem transitions, and fails closed on
  ownership, scope, recovery, safety, or concurrent-change ambiguity.
- Added the explicit-only `nosleep4mac` skill with one no-argument,
  idempotent workflow that atomically converges a public-safe per-user macOS
  LaunchAgent running `/usr/bin/caffeinate -s`. It preserves display and
  battery sleep, verifies the exact AC-only assertion, repairs stopped or
  safely drifted managed state with rollback, and leaves healthy repeated runs
  byte-for-byte and PID-stable.

### Changed (continued)

- Default local installation now installs skills, all reviewed hooks and
  registrations. `--agent claude` selects Claude homes/settings; Codex remains
  the default. Preserved ownership, backups, removal and explicit hook-only
  modes, with strict dependency/configuration preflight and Python 3.11 minimum.
- Converted `align-skill` to a portable core with Codex/Claude validation
  profiles. Retained OpenAI metadata, intentional `config-codex` behavior and
  Implement/SDLC authorization, commit, state and recovery contracts.
- Added Claude invocation metadata and native hook/worker identity adapters;
  retained one bounded Stop arbiter and preserved unrelated Claude settings.

- Made `python-project` uv-first for new scaffolds while preserving existing
  package managers unless migration is requested. The skill now treats
  `pyproject.toml` as dependency intent and generated `uv.lock` as the reviewed
  install graph, separates development groups from consumer extras, uses
  locked uv commands in Makefile and CI templates, pins every CI action and uv,
  binds generated systemd units to the project-owned environment and an
  explicitly generated importable module, removes overridable
  virtual-environment deletion, and adds dependency trust, library lower-bound,
  resolver-failure, trigger, quality, and deterministic contract coverage.
- Strengthened `ai-agent-design` with an explicit provider-neutral runtime
  architecture that separates trusted control and policy, model-directed
  execution, and durable session state behind versioned interfaces. The skill
  now requires, when applicable, effect-aware checkpoints, bounded agent loops,
  user and operator controls, recoverable context compaction, governed memory
  curation,
  credential mediation, sandbox and artifact boundaries, independent outcome
  verification, resume compatibility, and ambiguous-effect reconciliation.
  Additional quality cases cover controlled effects, governed memory, and a
  deterministic-code lower bound. Direct calls retain their class across
  bounded transport or schema-repair retries, deterministic-only designs skip
  AI component selection, and one policy gateway owns approval decisions while
  tool boundaries enforce them. Provider and runtime technology selection
  remains owned by `ai-stack` when an AI component is actually required.
  Alignment now persists authorized effect intent before dispatch, gives the
  deterministic-only result precedence over an initial stack-review request,
  and adds a quality case for the non-recursive originating `ai-stack`
  contract-return path.
- Shortened and front-loaded all 69 repo-owned skill descriptions while
  preserving their invocation policies, primary trigger intent, adjacent
  routing boundaries, safety constraints, full workflow instructions, and 724
  canonical positive/near-miss trigger cases, adding two focused cases for the
  Agentic SDLC PR publication boundary. The aggregate description
  payload is roughly half its previous size, reducing Codex's initial skills
  context cost without changing installed copies or skill workflow bodies.
- Upgraded `align-skill` to make authorized writable targets lean and
  independently evaluable. Alignment now reviews directive quality, removable
  no-op prose, calibrated workflow freedom, focused domain references, and a
  soft 500-line `SKILL.md` budget; creates canonical target-specific trigger
  CSVs with at least three positive and three near-miss negative cases; selects
  proportionate deterministic or output-quality evidence; and reports static,
  fresh-runtime, and quality proof separately. The validator adds an
  independent `--require-evals` gate while default catalog validation remains
  compatible with legacy skills that have not yet been aligned. Long or
  overloaded targets now use a conditionally loaded semantic refactor that
  classifies instruction ownership, preserves safety rationale and rare
  gotchas, records comparable line and token cost, separates independent jobs
  only when their triggers and outcomes justify it, and permits specific
  evidence-backed exceptions above the soft budget. Trigger-eval validation
  now rejects symlinked file or directory components and keeps raw IDs and
  prompts out of duplicate diagnostics.
- Refined `design` and `ai-stack` around the least-agentic sufficient
  architecture and revised `ai-stack` around a Pydantic AI-first portable
  Python runtime for direct requests, bounded agents, and specialist agents.
  The application owns its logical runtime facade, canonical state, tool and
  authorization boundary, capability and governance routing, retry and
  replay-safe fallback policy, budgets, telemetry, evaluation, and release
  identity. Provider settings remain explicit, Pydantic AI capabilities and
  Harness are conditional specialist layers, and provider-native agent SDKs
  require a documented separate-runtime escape decision. The lean path stays
  in-process; graphs, gateways, queues, durable engines, multiple stores, and
  multi-agent topologies remain trigger-driven. Direct-call behavior now
  selects between the low-level direct API and a no-tools single-request
  `Agent` from required runtime services rather than framework naming;
  authenticated resume and cancel mutations require optimistic concurrency,
  and the durable workflow owner is selected from workload evidence.
- Replaced the Implement README's text-only lifecycle map with a
  polished visual workflow that distinguishes long-lived and temporary Git
  roles, isolated worker commits, verified wave promotion, repeated dependency
  waves, run finalization, and explicit public source integration.
- Project compatibility intent is now semantic and project-scoped. A clear
  statement that existing users depend on safe future code or interface changes
  produces durable rules for supported APIs/imports, CLI behavior,
  configuration, persisted formats, and upgrade paths without requiring `GA`
  or `backward compatibility`; breaking those surfaces requires explicit
  approval, migration or deprecation planning, and regression coverage while
  internals retain one canonical path. Personal global defaults are never
  copied or allowed to suppress explicit project intent, active sufficient
  project instructions are reused, and an incomplete same-directory override
  fails closed. Nested selected projects now resolve instruction discovery from
  the nearest effective marker ancestor within the enclosing Git worktree
  while retaining their own receipt, evidence, and `AGENTS.md` target scope.
- Upgraded Implement and Agentic SDLC editable prompts to prompt-v3.
  Every full prompt ID now has an exact collision-safe short reference stored
  in metadata and prefixed to its filename, and public `run` accepts the ref,
  full ID, exact filename, or managed path. Initialization performs a one-time
  journaled and retryable v2-to-v3 metadata/name migration, repairs mutable
  queue/run pointers, and leaves immutable historical revision bytes unchanged;
  there is no v2 write path. Bound direct material turns can create a lossless
  multiline objective or append a timestamped refinement with stale-base
  rejection, and their operation marker makes interrupted merge retries
  exactly-once.
- Narrowed the project-contract hook to the authority it actually owns:
  selected-project lifecycle sequencing and canonical
  `${CODEX_HOME}/project-specs` state. Fixed writes to config, hooks, task
  state, installed skills, credentials, and other external user files now pass
  through epoch-neutral to Codex, OS, destructive-action, and domain-policy
  owners. `config-codex` now distinguishes a proven repo-owned false denial
  from an external or unrepairable policy, repairs canonical source and installs
  it through the provenance path, then retries the identical authorized edit
  without alternate writers, redirection, installed-only edits, or guard
  disabling.
- Refactored the session-private `$troubleshoot` report obligation around one
  concise outcome, cause/fix, verification, and exact next-action report. The
  new `DIAGNOSED-FIXED` classification distinguishes a proven, repaired, and
  source-validated causal owner from complete end-to-end `VERIFIED_FIXED`
  activation. Ordinary incomplete, malformed, partial, `FAIL`, or `UNKNOWN`
  reports are advisory and cannot request another turn, deny tools, or emit a
  generated fallback; sensitive output, invalid trusted state, missing
  authority, peer Stop policy, and exact remediation-budget exhaustion remain
  fail-closed. Remediation authorization remains on its independent schema.
- Corrected `troubleshoot` fresh-state pending guidance to refer to the prior
  terminal marker instead of assuming it was exhausted. A resolved-marker to
  independent-blocker regression now verifies the exact patch-only handoff and
  authorization promotion.
- Fixed project-contract `PreToolUse` classification for read-only
  `find -exec stat` compositions and exact `git branch --show-current`
  inspection while keeping arbitrary `find -exec` helpers and other branch
  actions material. Canonical project-instructions guidance now includes the
  explicit Codex home and absolute current-session private paths required by
  the hook, and malformed coordinator feedback names those inspect bindings.
- Bound lifecycle-owned project-instructions inspect, render, plan, apply,
  verify, and seal evidence to the canonical current-session private bundle.
  Alternate same-project bundles and malformed coordinator-shaped
  commands now fail closed. PostToolUse also treats admitted canonical spec
  reconciliation as epoch-neutral and invalidates a concurrently completed
  plan, armed seal, or seal when an earlier successful material write reports
  late, preventing stale lifecycle completion.
- Clarified that lifecycle reconciliation applies and verifies an explicit
  project-instructions decision rather than promising `AGENTS.md` creation.
  Missing plus `not-needed` now has direct render/apply/verify coverage and is
  reported as a successful no-file outcome; the installed-hook refresh removes
  the stale per-edit sentence that caused the ambiguity.
- Changed project-contract reconciliation to keep successful PostToolUse
  accounting silent while preserving per-write epochs, concurrent recorder
  convergence, failure discrimination, and stale-plan sealing protection. Stop
  now requests one accumulated semantic review; requirements change only for
  accepted intent, design changes only for implemented boundaries or evidence,
  and implementation-only or reverted deltas can revalidate and seal with
  byte-identical specs. The PostToolUse registration no longer carries a static
  status message.
- Changed `project-agent-instructions` to a single v3 managed-tail contract.
  Needed rules can attach to a tracked human `AGENTS.md` without changing any
  existing byte; later human-prefix edits remain outside automation ownership,
  while marker or managed-body edits fail closed. Refresh preserves the exact
  prefix, retirement restores it or deletes a generated-only file, v1/v2
  markers require manual resolution, and Implement plus Agentic SDLC
  consume the shared v3 schemas and `attached` outcome.
- Documented the current source-hook catalog in the root README: five
  installer-discovered bundles, 13 source entries converging to 11 distinct
  registrations, seven manifest-referenced entrypoints, event-specific
  behavior, concurrent peer boundaries, matcher aliases, single-Stop
  arbitration, and the source-versus-installed trust boundary. The surrounding
  ownership and `--install-all-hooks` guidance distinguishes peer policies and
  dynamic bundle discovery.
- Made pending `troubleshoot` remediation-budget repairs actionable across
  UserPromptSubmit, PreToolUse, and Stop. Missing or invalid markers and invalid
  same-blocker versus independent-blocker transitions now retain their precise
  bounded validation reason instead of falling back to a generic pending
  message. Fresh-tranche guidance requires the complete canonical v4 marker,
  including `blocker_summary`; invalid active-resize markers get atomic restore
  guidance, while deleted resize markers fail closed without suggesting a
  budget reset. Authorization binding, patch-only repair, terminal locks, and
  the one-continuation Stop bound remain unchanged.
- Refactored Implement around persistent Worktree-owned per-project
  lanes. `workspace init` is idempotent by canonical repository, named source
  ref, and scope; it permits dirty source state while basing the lane only on
  committed `HEAD`. Runs now acquire monotonic generations with repository-wide
  claims, may execute back-to-back, and leave immutable pending receipts.
  Generation numbering remains monotonic across explicit lane removal and
  reincarnation. Reuse/refresh now shares the lane transition lock with run
  acquisition and removal, repository claims publish only after a complete
  peer scan, and removal atomically guards lane-ref deletion with the exact
  durable source ref/head proof.
  Added public `integrate [project-folder]` for validated two-parent source
  promotion plus same-lane rearm, and `workspace remove [project-folder]` for
  proof-gated explicit cleanup that preserves prompt/run history. General
  Worktree schema-v4 and public lifecycle behavior remain compatible, while
  public Worktree integration/removal reject Task lanes. The Implement
  README now provides a generic post-run operator workflow covering source
  integration, primary-checkout manual acceptance, defect follow-up,
  independent publication, and optional lane retirement. It also defines the
  primary checkout, persistent lane, temporary wave and worker worktrees,
  source integration candidate, and private prompt state; distinguishes
  internal wave integration from public source integration; and explains that
  lane cleanliness is a managed precondition, not a request for a manual
  `$commit` or destructive cleanup. The Implement contract smoke test
  now preserves those core README distinctions.
- Changed `implement workspace init` to ask VS Code to reuse its last
  active window for the generated `CODE` + `PROMPTS` workspace instead of
  always opening a new window. Focused tests now lock the workspace and prompt
  editor arguments, and the runtime contract documents the extension-host
  restart boundary.
- Clarified in the Implement README that `workspace init` creates no
  project documentation, while `run` creates or updates Task
  Implementer-managed `docs/requirements.md` and `docs/design.md` regions and
  rejects Agentic SDLC-owned specification schemas.
- Hardened Implement prestart recovery with a coordinator-owned,
  compare-and-swap lease rearm at the exact clean assigned base. A fresh lease
  preserves the immutable assignment and existing wave/generation resources,
  stale workers cannot start with the old lease, interrupted responses recover
  by re-observing the current lease, and active, conflicting, or mutated
  prestart state fails closed.
- Hardened `project-agent-instructions` to schema v2 with owner-issued full-spec
  and traceability receipts, layered effective Codex config fingerprints,
  selected-project root markers, tracked evidence locators, structured
  deterministic rules, a 2 KiB preferred and 4 KiB hard body budget, public
  portable output independent of personal global instructions, separate exact
  ownership receipts, explicit exact-digest adoption and retirement, and
  recovery artifacts that block every transition. Legacy v1 output now fails
  closed without a compatibility shim. Owner validators are replayed rather
  than trusted by name, current file-based Codex profiles are fingerprinted,
  rendered paths and common credential forms fail closed, and retirement
  preserves concurrent replacements. Target writes are descriptor-anchored,
  and refresh/retirement backups remain durable until private transition state
  is persisted. Creation now rechecks recovery artifacts at the final anchored
  mutation boundary, dot-segment root markers are rejected, and spec, renderer,
  or evidence projection drift refreshes stale marker provenance even when the
  rendered body is unchanged. Empty root-marker lists follow Codex's
  no-parent-traversal semantics; ignored targets, untracked human instruction
  sources, control-character rule injection, incomplete requirement coverage,
  and Agentic marker/body mapping drift now fail closed. Implement and
  Agentic SDLC issue receipts only for tracked specs, and Task dispatch proves
  specs plus active/ancestor project instructions belong to the exact clean
  integration contract commit. Project-file changes require a fresh Codex
  session. Added a concise skill README covering the coordinator-only flow,
  decision and ownership model, safety boundaries, source layout, and focused
  validation without promoting private helper actions into a public interface.
- Standardized side-effect-free `$skill-name --help` and `$skill-name -h`
  behavior across all repo-owned skills. Help now reports concise purpose and
  invocation policy, shows exact usage for every public action, and describes
  every public action, positional argument, and flag in one concise line while
  keeping private helper actions and flags private. Internal and
  coordinator-only skills report that they have no standalone public workflow
  action; `align-skill`, its templates, and the shared validator enforce this
  contract for created, existing, and future skills.
- Added primary-anchored `worktree integrate` preflight and exact-head guards.
  Fresh explicit integration may now delegate safe whole-repository commits for
  an ordinary dirty child and then its dirty source before candidate creation;
  durable source-scoped preparation claims serialize competing lifecycle
  owners, reviewed-tree proof detects hook-added content, and nested ownership,
  orphan candidates, relocated-source publication, lease-acquisition races,
  interrupted handoffs, active attempts, unsafe dirt, and head races fail closed.
  Successful preparatory commits are retained for retry. Documented the serial
  child-integration topology and source-only publication boundary.
- Aligned every Implement and Agentic SDLC `worktree` composition
  boundary with the explicit-only outer lifecycle. Coordinators now return the
  exact integration command and stop for a fresh user invocation; the Agentic
  Stop hook refuses to auto-continue `outer-integration-pending`; publication
  skills keep managed children local; and runtime allowlists plus a canonical
  static test reject public `add`, `integrate`, or `remove` calls from private
  coordinator interop.
- Kept Implement and Agentic SDLC as separate peer development domains
  over the shared Worktree lifecycle. Ordinary task leases and Agentic
  preparation now reject Implement persistent lanes before state or
  resource mutation. Agentic execution hard-cuts to coordinator v7, task v4,
  and assignment v3; adds coordinator arm/watch, worker start/direct heartbeat,
  bounded prestart/read-only/stall/runtime enforcement, and coordinator-owned
  task commits; rejects indexed gitlink and tracked-symlink claims before
  resources; gives prestart scope violations fail-closed precedence; supports
  exact confirmed-stopped prestart requeue; journals task-finish intent for both
  commit/result crash windows; terminates each sequential worker process group
  on every post-spawn failure; rejects incomplete live Task lane branch
  identity; and makes verifier capability names resolve to declared regression
  tests.
- Closed two Implement cross-lane claim gaps. Replanning now extends the
  active generation's Worktree-owned claims before replacement state is
  persisted while retaining earlier claims conservatively. External database,
  Kubernetes, Terraform, migration execution, and publication domains now add
  class-wide sentinel claims so distinct keys cannot bypass singleton behavior
  in separate lanes.
- Made successful `$worktree add` and exact `--reuse` hand off directly into
  the returned project directory for subsequent development commands, with a
  read-only child identity check. The skill now distinguishes command workdir
  routing from a persistent parent-shell, Codex-workspace, or editor switch;
  editor retargeting remains explicit and lifecycle actions remain anchored to
  the primary checkout. Exact reuse also fails closed when the selected project
  scope is no longer a directory.
- Made description-less `$worktree` creation derive its public-safe task slug
  from the resolved project directory basename instead of the generic `work`
  label. The helper now reports that resolved slug with created, reused, and
  inspected lifecycle output; explicit task slugs and exact reuse/duplicate
  guards remain authoritative. Existing generic-`work` lifecycles remain
  accessible only through an explicit `--task-slug work` exact reuse.
- Hardened the local-source `worktree` composition contract. Rejected `add`
  preflights no longer create or redirect private state; canonical non-symlink
  state paths are shared by manifests, reservations, leases, and locks.
  Publication guards now classify primary and linked checkouts, integration
  candidates, and Task/Agentic workers from durable ownership instead of branch
  config alone. Ownership manifests use hard-cut schema v4 to retain the exact
  lease owner, token, and `active|released` participation state. Outer leases
  use hard-cut schema v4 with an ordered promotion history, expected-head
  compare-and-set, resource-resurrection checks, terminal release receipts, and
  durable removal-intent snapshots across receipt/manifest deletion crashes.
  Implement and Agentic SDLC now reconcile local interop against live
  clean Git plus durable lease truth, and Agentic promotion persists lease proof
  before local interop and coordinator `promoted` state. Deterministic gates now
  require removal-crash recovery, successive promotion history, both publication
  consumers' managed-worktree guards, canonical project-scope rejection, Git
  operation preflight, and the exact managed-child integration handoff. Agentic
  multi-feature runs now reuse the run-scoped lease at each live feature base
  and reconcile a later promotion from the exact lease-history predecessor.
  Atomic state replacement and ordered receipt, manifest, reservation, and
  removal-intent deletion now fsync their containing directories. Worker
  session claims are fully written and fsynced before atomic no-replace
  publication, eliminating empty-claim races and crash-stranded final claims.
- Reworked `worktree` into a hard-cut local-source lifecycle. `add` now requires
  the complete primary checkout to be clean on a named non-default branch and
  creates a no-upstream child from the exact local `HEAD`; `--project` is only
  a starting-directory label. `integrate` uses a durable private recovery
  worktree, exact two-parent merge proof, non-mutating combined validation, and
  ff-only source promotion. Child push/PR actions are rejected and `remove`
  now depends only on exact local unused-or-integrated proof. Implement
  and Agentic SDLC use managed-local promotion, release into this outer
  integration handoff, and record exact source-integration proof before
  completion. Older worktree, interop, and coordinator schemas are unsupported.
- Added a hook-free global live-product-validation invariant and detailed
  `troubleshoot` proof contract. Each trial freezes its declared workflow, and
  later changes start a new lineage rather than laundering prior intervention.
  Codex may operate that workflow and perform authorized stabilization or
  recovery without weakening production or high-impact approval boundaries,
  but out-of-band mutations that perform, bypass, or pre-satisfy product-owned
  steps now mark the affected evidence intervened; nominally read-only actions
  are classified by their criterion-relevant effects. Product-fixed claims
  require owner-correct implemented repair, replay from a declared or
  independently proven known-good checkpoint before the earliest product
  divergence or contamination, quiescent prior writers, observed product-owned
  transitions, and independent postconditions; checkpoint replay does not
  overclaim whole-workflow success. Config Codex validates exactly one
  canonical compact managed global policy, recognizes active ATX and Setext
  policy headings while ignoring fenced examples, rejects duplicate or
  override-like conflicting sections, and adds no hook.
- Unified Git-worktree ownership across `worktree`, Implement, and
  Agentic SDLC. Workflows now resolve the actual symbolic `origin` default,
  automatically create deterministic `feature/*` promotion branches when
  starting there, reuse recorded non-default/managed identities, and bind PR
  authorization to the exact promoted head plus recorded default branch and
  SHA, failing closed on later default drift. Public worktrees support explicit
  exact-name reuse without altering dirty changes. Shared promotion is ff-only
  under a common-Git-directory lock. The `--project` documentation now makes
  clear that it selects an existing repository-relative operating scope, not a
  worktree destination or branch-naming input. Worker worktrees are removed
  after combined evidence, integration worktrees after promotion, and all
  internal refs are deleted with expected-old SHAs. Upgraded Implement
  coordinator state to v5 and wave state to v4, Agentic SDLC coordinator state
  to v5, and made corresponding hard schema cuts to worktree ownership, lease,
  and reservation state.
- Made the `troubleshoot` remediation budget session-configurable with optional
  `$troubleshoot --attempt-limit=N --time-limit-minutes=N` flags, 5/120
  defaults, and hard 10/180 maxima. Bare invocations preserve the profile,
  partial overrides preserve the other field, explicit 5/120 resets it, and
  active reductions at or below consumed work fail without exhausting or
  changing the tranche. A dedicated `UserPromptSubmit` hook writes a bounded,
  atomic, workspace/session/turn-bound private authorization; v4 markers bind
  exact values to it, pending active resizes preserve the ledger and counters,
  and a terminal lock prevents exhausted state from being reopened without a
  new user instruction. Marker deletion now remains fail-closed under that lock
  while still admitting an exact marker restore. Previous v3 state is
  repair-only and is not reinterpreted. Kept attempt limits, retry-admission
  rules, blocker-tranche semantics, and exhaustion reporting out of the global
  `AGENTS.md` template so the workflow skill and optional enforcement hook
  remain the canonical owners at their respective boundaries. Config Codex now
  rejects stale managed blocks that still contain either policy version.
  Task-specific earlier stops remain workflow-owned, and free-text override
  summaries record same-blocker continuation but cannot authorize numeric
  limits. The workflow still requires new evidence and a new falsifiable
  hypothesis before every retry and requires newly written state to use the
  canonical v4 schema.
  It preserves historical exhausted v1 report delivery, makes previous v2 state
  fail closed for exact marker repair instead of adding a dual-limits
  compatibility path, and keeps fallback reports bounded while covering every
  counted attempt. The skill now requires the hook-provided terminal report to
  be returned verbatim so exact marker-derived fields are not paraphrased away.
- Made partial planned remediation-attempt markers recover atomically. The
  canonical ledger now explicitly contains only post-verification records;
  planned and in-progress work remains in prose with an empty ledger. The hook
  reports every missing canonical field together and gives one remove-or-
  complete repair action instead of prompting field-by-field repair cycles.
- Split complete application scaffolding into three explicit ownership layers:
  `app-stack` now emits a closed logical-only technology handoff;
  `scaffold-project` schema v2 owns repository topology, per-path routing,
  digest-bound normalized candidate inputs, validation provenance, approval,
  and guarded apply; and `frontend-project` deterministically materializes exact
  React/TypeScript/Vite candidates inside its assigned root. The frontend
  contract now includes an entrypoint and optional route shell, names-only
  `.env.example`, typed public `VITE_*` validation, and opt-in component-local
  Oxlint and Prettier profiles. App-stack-approved frontend package-manager,
  version, profile, runtime, and capability decisions are rechecked against
  candidate inputs, and unsupported required web UI profiles fail closed.
  App-stack handoff schema v2 now carries a closed component class and
  canonical technology name; scaffold finalization rejects omitted required
  components, kind drift, application technology drift, mixed assigned-unit or
  runtime contracts, unsupported non-frontend capability selections, unknown
  frontend capability IDs, and external-service substitutions. Runtime units
  now bind explicitly to their logical capability. Frontend requests accept
  only npm, pnpm, Yarn, or Bun and reject separator-normalized public
  API-key/access-key variable names.
  Generated TypeScript includes Vite client types, while Markdown display names
  are HTML-safe before Markdown escaping. Schema-v1 scaffold bundles are
  rejected without a compatibility path.
  External scaffold and frontend JSON documents now reject duplicate object
  keys and non-standard numeric literals before structural or digest
  validation.
- Added coordinated-candidate scope to Python, Terraform, Helm, GitHub
  Actions, `.gitignore`, and shell specialists so `scaffold-project` can
  collect exact private candidates without overlapping target writes or
  repository-root ownership. `app-stack` and `design` now emit one-way bounded
  scaffold handoffs after architecture approval without calling back from the
  scaffold workflow or starting Agentic SDLC.
- Integrated `project-agent-instructions` into Implement after managed
  specifications and before contract commit or worker dispatch, and into
  Agentic SDLC after design and before auto-steering or planning. Both
  workflows now checkpoint the conditional decision, invalidate it when
  specifications or inherited policy drift, preserve `workspace init` as
  private-state-only, and allow only provenance-owned generated `AGENTS.md`
  changes in their scoped contract commit. Added workflow, handoff, verifier,
  steering, alignment, documentation, and source-installed parity coverage.
- Added durable nested-project conflict and precedence rules to the global
  Codex instruction template and live global instructions: read every
  applicable ancestor/project instruction file, keep higher-level safeguards,
  stop on irreconcilable conflicts, and explicitly reload newly generated
  project instructions in the current session.
- Redesigned the Agentic SDLC workflow image as a taller, readable task-to-skill
  map with substantially larger typography, an explicit `sdlc-start`
  coordinator, all 19 golden-path task owners, clearer conditional failure
  routing, and readable stop-budget and private-evidence text. Arrow paths now
  meet the base of each arrowhead and every arrowhead tip touches its
  destination boundary. The design document now embeds the canonical SVG
  directly, while the generated PNG remains synchronized as a fallback.
- Changed `code-review` so a direct standalone `$code-review` invocation
  completes the initial review, fixes only safe in-scope findings, validates
  each fix with focused red-before/green-after repository-native proof, reviews
  its touched diff, and returns the complete prioritized fixed and gated
  ledger. Already-green or unrelated checks cannot authorize remediation. The
  skill itself no longer resolves, loads, or invokes `align`; a caller or outer
  orchestrator remains responsible for any separate repository policy
  requiring alignment. Implicit, nested, and explicit no-write requests such
  as review-only, audit-only, or report-only remain non-mutating, including
  exact restoration of their initial worktree state. All modes use no-write or
  no-cache validation settings where available and clean exact task-created
  artifacts. P0-P3 priority remains independent of remediation safety. `align`
  keeps its child `code-review` lane report-only and retains ownership of
  cross-surface remediation, while its final gate also removes exact
  task-created validation residue.
- Added an evidence-guided Agentic SDLC repair loop with immutable
  `failure-event-v1` and `diagnosis-v1` records, stable blocker identity,
  deterministic classification, atomic `repair-control-v1`, an append-only
  repair journal, and bounded blocker/feature dispatch budgets. Proven
  mechanical causes now bypass diagnosis; ambiguous or persistent failures use
  `troubleshoot` as a conditional, no-committed-fix diagnostic branch that
  returns through classification. Inconclusive evidence stops instead of
  becoming speculative redesign, while positive system-contract proof and
  durable approval gate broader design changes. Post-wave implementation
  repairs use immutable corrective plan vN+1, preserve full task definitions
  and digests, append diagnosis/oracle-bound waves, require digest-protected
  oracle proof in `worker-result-v4`, and rerun the original
  evaluator oracle plus invalidated gates at the new integration commit. A
  process-locked revalidation cursor prevents successful repairs from reaching
  UAT or publication until immutable commit-bound evidence clears every
  invalidated gate. Pre-commit evidence follows the live integration HEAD;
  final commit evidence is accepted only after promotion, a clean matching
  project HEAD on the recorded base branch, and verified integration worktree
  and branch cleanup.
  Added deterministic classifier, evaluator, corrective-plan, execution,
  worker, Stop-hook, troubleshooting, and workflow-verifier coverage and
  regenerated the workflow diagram around the bounded repair and design loops.
- Replaced the dense text-only Agentic SDLC workflow diagram with a colorful,
  accessible architecture image while retaining the precise searchable phase
  order in the design document.
- Bound every canonical remediation attempt to its marker's exact blocker key.
  The optional `troubleshoot` guard now rejects missing, mixed, or carried
  attempt identities as invalid marker state, so three repairs against one issue
  cannot exhaust a causally independent issue. Added adversarial PreToolUse and
  Stop regressions plus aligned skill, hook, eval, metadata, and catalog
  contracts; semantic blocker classification remains parent-owned.
- Aligned the Agentic SDLC PR handoff around one immutable promoted SHA.
  Active-run `create-pr` is now publication-only after passing UAT and lease
  release, while `review-pr` is findings-and-readiness-only; any branch-changing
  fix returns through failure classification and the coordinator so affected
  validation, documentation, alignment, commit, UAT, and publication gates
  rerun. `sdlc-merge-pr` now accepts only an explicit, exact-command merge while
  the remote head still equals the promoted and reviewed SHA. Updated the
  design, state schema, failure taxonomy, skill metadata, catalog, and verifier
  contracts to match the coordinator-v4 workflow, lifecycle `--resume`,
  Computer Use GUI routing, session claims, and bounded observability
  evaluation. The verifier now treats `nebius-grafana-query` as an installed
  runtime dependency and includes its source digest in parity and verification
  identity checks.
- Integrated `nebius-grafana-query` as a narrowly gated structured evidence
  provider for `troubleshoot` and `sdlc-evaluate`. The consumers now decide
  relevance, authority, deployed scope, interpretation, and grading; the
  provider performs one lazy readiness/discovery check per workflow run, skips
  the path without repair or retry when unavailable, applies six-query fast
  and four-query deep limits within one cumulative ten-query budget, round-trips
  connectivity plus total and per-stage remaining budgets, rejects invalid
  requests before tool use, redacts untrusted telemetry, and returns a fixed
  facts envelope with data gaps and query cost without claiming root cause or
  acceptance. Evaluation deep queries are limited to named attribution,
  coverage, or dependency interpretations of predefined gates, and canonical
  rejection reasons map deterministically to the SDLC failure taxonomy.
  Troubleshooting retains causal proof and maps decisive missing telemetry to
  `BLOCKED_MISSING_EVIDENCE`; SDLC evaluation limits live observability to
  predefined operational gates, keeps production workloads prohibited, and
  records pass, fail, or inconclusive criteria. Embedded troubleshooting now
  requires a decision-changing question plus non-Grafana provenance for one
  matching signal before readiness, passes that admission as a provider-checked
  structured signal fit, starts with one cheapest matching query per provider
  invocation, treats query allowances as ceilings rather than targets, and
  forbids speculative datasource discovery or telemetry-family fan-out. SDLC
  evaluation now applies the same zero-call signal-fit gate plus a
  provider-checked criterion fit containing the exact measurement,
  candidate/control attribution, coverage, and pass/fail/inconclusive rules;
  it also admits only one grade-changing query per provider invocation instead
  of batching generic telemetry families.
- Hardened `nebius-grafana-query` with one pinned absolute query window,
  explicit `any` versus broad-scope semantics, evidence-gated federation,
  cardinality preflight, exact decomposition of recomposable backend failures,
  and ranked signal-aware reports. Reports now sort problem-first on the
  requested field, display a bounded top 20 with coverage disclosure, use
  per-group minimum/average/maximum only where valid, derive counter
  increase/rate instead of averaging raw counters, and separate access
  evidence from query and tool health.
- Made the config-owned default Nebius CLI profile's configured project the
  automatic runtime authority when no explicit task selector exists. The auth
  hook resolves it with sanitized `nebius profile current` plus
  `nebius config get parent-id`, while explicit task selectors keep precedence
  and raw-token helper children remain explicit-selector-only. Added
  `nebius/references/project-selection.md` so other Nebius implementations can
  reuse the same authority, validation, and fail-closed lookup contract without
  parsing the CLI configuration YAML directly.
- Refactored `install-grafana-mcp-for-nebius` to pin and revalidate one human
  Nebius CLI profile, isolate private token state by server/profile, sanitize
  agent and competing Grafana credentials, rotate token-file auth with bounded
  failure handling and stale-lock recovery, require current token-file support,
  pre-mint and reuse a fresh startup token, renew stale startup state before MCP
  launch with foreground browser authentication when necessary, enforce a
  bounded 300-second Codex startup timeout, compare exact structured Codex MCP
  values while digest-binding and atomically changing only that timeout, use
  separate 90-second background and 210-second foreground refresh-lock budgets,
  validate the complete trusted wrapper path, and enforce read-only MCP
  arguments. Expanded
  `nebius-grafana-query` with
  fail-closed one-or-many tenant/project/resource scoping, attributed
  multi-datasource fan-out and aggregation provenance, bounded
  metrics/logs/traces, proxied Tempo tools, and strict GET-only
  datasource-proxy fallbacks.
- Hardened `troubleshoot` retry admission so each blocker tranche has a
  non-overridable three-attempt maximum, every retry requires newly acquired
  evidence and a genuinely new evidence-derived hypothesis, repeated or
  evidence-free retries fail closed, and all repeated-failure stops return a
  structured investigation report before further work.
- Routed system-contract-changing `troubleshoot` remediations through `design`
  after causal proof and before implementation, while keeping even difficult
  repairs inside one existing private boundary in `troubleshoot`, preserving
  its verification and reporting ownership, and sending active Agentic SDLC
  failures through classification and coordinator routing first.
- Made `config-codex`'s create-only `config.toml` template an explicit
  public-safe recovery baseline derived through a documented allowlist rather
  than a live-config copy. Recovery now preserves portable Sol/xhigh/Fast,
  agent, task-state, and public MCP settings while excluding personal project
  lists, absolute paths, secret-bearing values, private/plugin-managed
  integrations, desktop/generated state, notification commands, and
  undocumented keys; executable MCP dependencies are version-pinned, missing
  configs are created through an atomic no-clobber `0600` renderer, and
  existing laptop configs remain patch-only.
- Narrowed `install-grafana-mcp-for-nebius` to explicit installation,
  configuration, authentication repair, external-Grafana setup, and
  datasource-list readiness validation. Routine datasource, dashboard,
  PromQL, LogQL, and trace-tool questions now hand off to the read-only
  `nebius-grafana-query` skill without a legacy query path in the installer.
- Aligned the public Codex config template, local preflight, global-context
  setup guidance, fixture validation, and installed skill copies on
  `agents.max_concurrent_threads_per_session = 16`, removing the legacy
  `agents.max_threads` alias and undocumented `agents.max_depth` setting from
  the reusable baseline.
- Required standalone custom-agent files to self-identify with aligned,
  non-empty `name`, `description`, and `developer_instructions` metadata while
  remaining read-only, with redacted regular non-symlink target validation plus
  source, mirror, fixture, and preflight coverage.
- Updated the public Codex config baseline to use `gpt-5.6-sol`, `xhigh`
  reasoning for normal and Plan modes, and the Fast service tier by default.
- Refactored the read-only `code-info` skill to accept explicit project-folder
  paths and report concise project descriptions, documented features, CLI
  command hierarchies through three levels, separated code/test/docs/config LOC,
  project packages, direct and statically selected/resolved dependencies, and
  approximate pinned Redis/SQLite size comparisons. Added temporary-fixture
  unit coverage and kept project code, manifests, package managers, builds,
  and tests unexecuted during inspection.

### Fixed (earlier entries)

- Fixed Implement's run-owned project-contract lifecycle adapter after a
  sealed promotion-review correction advances the retained integration checkout.
  The adapter now binds the initial prepared wave to its original base and an
  active correction to its exact recorded contract commit, admitting an adopted
  contract head only when the owner journal remains authoritative. It retains
  the existing branch, registered linked-worktree, common-Git-directory, clean
  or exact staged-spec-pair, selected-project, helper, command-digest, and
  private-path checks. A real-Git
  regression now crosses sealed contract adoption and the hidden lifecycle
  authorization instead of relying only on the mocked dispatch gate, and
  rejects unrelated descendants, forward or stale journal identity,
  original-base substitution, and an independent repository substituted at
  the retained integration path.
- Fixed retained Implement runs that were blocked when a sealed project-
  contract reconciliation left only canonical requirements/design and a
  provenance-only `AGENTS.md` dirty in the persistent lane. A hidden current-v7
  owner transition now binds the sealed lifecycle, instruction-state, impact,
  and file digests; journals one coordinator-owned integration commit; and
  admits the overlay only while lane bytes, integration ancestry, and the lease
  remain exact. Promotion journals temporary lane cleanup and restores the
  overlay after interruption or failure. Promotion-review correction graphs now
  advance one dependency-ready frontier at a time, and a resource-free future
  task may change only its dependencies when its correction target is indexed.
  Arbitrary, staged, untracked, partial, symlinked, or unsealed dirt remains
  blocked.
- Fixed Implement correction replanning after completed waves. The
  coordinator now hashes the final combined indexed wave plan instead of only
  the replacement tail. A private current-v7 owner recovery accepts only the
  proven historical tail-digest signature, exact caller-bound old and combined
  digests, a done retained prefix, consistent deterministic replacement state,
  and no live replacement worker; it journals a plan-basis-first repair and
  never changes task, Git, Worktree, lease, promotion, or public workflow
  state. Focused real-Git coverage reproduces the resume blocker, rejects live
  worker repair, exercises interruption replay, refreshes and binds a validated
  spec-receipt-only `retain_plan` impact, rejects stale refinement and material
  impact, and reaches normal resume planning after recovery. Repeating an
  unchanged retained-prefix replan is now byte-idempotent and never blocks its
  active replacement wave.
- Fixed a long-running Implement/project-contract deadlock at the Stop
  boundary. The initial project lifecycle Stop from `implementation-open` now
  atomically enters `reconciliation-required`, preserves the implementation
  write epoch, clears stale planning bindings, and admits canonical spec
  reconciliation before generating its continuation. It no longer assumes a
  Stop-generated synthetic turn will emit `UserPromptSubmit`; concurrent
  material-write accounting retries safely and recursive Stop remains
  fail-closed.
- Fixed Implement cross-wave contract refresh while the outer project
  lifecycle remains implementation-open. The attested run-owned bridge now
  admits only exact read-only inspect/render at that phase as well as during
  reconciliation; terminal apply/verify and all existing run, checkout, path,
  command-digest, helper, and clean-worktree constraints remain unchanged.
- Fixed Implement prompt-session acceptance from a verified managed
  worktree lane. The prompt validator now admits either the canonical primary
  project or the manifest-proven lane project for the same scope while retaining
  strict prompt-root, source-root, and unrelated-project rejection checks.
- Fixed prompt-session exactly-once and lifecycle arbitration gaps: new
  objectives now publish their final marker-bearing bytes in one exclusive
  create, reserved operation-marker input is rejected, prompt results are bound
  to the exact event project workspace (including Task primary-to-lane scope
  identity), interrupted prompt-v3 pointer migration
  accepts already-repaired queue state, and the shared Stop arbiter stays within
  one 25-second monotonic budget. Prompt-v2 migration now changes frontmatter
  only, preserving body lines that resemble metadata.
- Guarded active-run `gh pr create` and GitHub PR-creation MCP calls with
  branch-, phase-, exact-HEAD-, UAT-, and expiry-bound authorization while
  allowing read-only PR inspection without publication authorization. Guarded
  pushes now allow only `origin` plus one exact current-branch refspec, and CLI
  or MCP PR creation rejects another head. Added regression coverage for exact
  authorized pushes, stale heads, missing expiry/UAT, extra refs, CLI PR
  creation, MCP read-versus-create classification, and explicit
  `--match-head-commit` merge authorization. The guarded merge command now
  requires one explicit PR number or URL and one canonical single-action shape;
  implicit PR selection, admin bypass, branch deletion, repository override,
  unsupported flags, shell operators, appended actions, PR-scope mismatch, and
  non-passing readiness evidence fail closed. Active Agentic SDLC GitHub merge
  MCP writes now fail closed in favor of the race-safe CLI path. Sensitive
  publication and merge actions must also be direct: wrappers, absolute
  executable paths, prepended commands, nested shells, operators, and
  redirections are denied, while quoted documentation searches remain allowed.
  CLI PR creation now requires an explicit matching `--head`.
- Made repeated `install-grafana-mcp-for-nebius` checks and applies explicitly
  no-change on canonical state, including avoiding redundant directory-mode
  writes, preserving private state and Codex registration bytes and metadata,
  and refusing a mismatched pinned registration without an explicit migration
  flag.
  Documented and tested the Nebius-auth hook boundary so denied parent commands
  are correctly treated as command-shape enforcement rather than setup failure.
- Fixed `grafana-nebius` startup closing before `initialize` when its private
  startup token was stale. The registered wrapper now runs the pinned,
  identity-checked `nebius iam get-access-token --profile` flow before
  launching `mcp-grafana`; only foreground startup may open browser
  authentication, background refresh remains noninteractive, and the canonical
  MCP registration provides the bounded startup time needed for that flow.
- Fixed the Nebius auth selector-discovery loop where even
  `nebius profile current` was denied for lacking the project selector it was
  intended to help discover. Default-profile lookup now clears ambient auth,
  validates bounded single-value output, and fails closed when the profile or
  configured `parent-id` is absent or malformed.
- Fixed `install-grafana-mcp-for-nebius` token-file capability detection on
  macOS binaries where `strings` embeds
  `GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE` inside a larger record, preventing a
  false unsupported-build result for compatible official releases. The runtime
  wrapper now also preserves the client's stdin stream when it backgrounds the
  stdio server instead of allowing non-interactive Bash to replace it with
  `/dev/null`. Scheduled token rotation now closes stdio so the next process
  loads the fresh credential, returns an explicit restart-required failure,
  and does not assume same-chat recovery, working around the upstream
  static-client behavior through `mcp-grafana` `v0.17.2`; unexpected
  refresh-worker exits also stop MCP with failure. Parent-side supervision now
  keeps the child unreaped, uses a process-start-bound STOP/KILL handshake
  before confirming restart-required state, and preserves natural exit status
  at the refresh boundary. Canonical registration post-write verification now
  includes the exact wrapper command, replacement rejects concurrent changes
  before removal, requires a typed simple stdio shape, and never replays prior
  command, argument, or environment values through process arguments. A failed
  canonical add now reports the recoverable missing-entry state without legacy
  rollback. Post-write drift is left intact for inspection instead of being
  deleted without ownership proof. Stopped-child supervision now KILLs the
  unreaped direct child on every post-STOP inspection failure, timeout, and
  parent-interrupt cleanup path so no suspended process can deadlock `wait`.
- Hardened the `global-context-management` local template validator by parsing
  Python templates without dynamic code compilation and by rejecting a
  non-canonical SessionStart command before running its smoke test without a
  shell.
- Fixed `troubleshoot` Stop-hook handling for historical exhausted markers and
  incomplete reports. Attempt labels now derive from ledger order, only
  exhausted v1 data markers receive a report-only compatibility path, and
  canonical v2 markers require new evidence in every state. Report validation
  now requires substantive per-attempt remediation, verification, result, and
  evidence fields bound to the guard's bounded redacted marker summaries and
  rejects sensitive assistant-authored reports. The single correction prompt
  contains a bounded redacted minimum report; if ignored, Stop terminates with
  that fallback in a UI/event-stream warning instead of recursing indefinitely.
  Fallback attempt fields escape report delimiters so the generated report
  validates itself, and a user-lowered attempt limit now also bounds the ledger
  length.
  Fallback redaction covers secrets, private or credential-bearing URLs,
  private IPv4/IPv6 addresses, internal hostnames and localhost, cloud
  access-key shapes, and Unix or Windows personal paths while retaining public
  vendor links and artifact identities as admissible evidence.
- Made remediation-marker result failures actionable by naming the two
  canonical values and distinguishing counted same-blocker failures from
  unverified progress and causally independent blocker transitions, preventing
  repeated repair attempts that only guess unsupported enum spellings.
- Reset remediation budgets per causally independent blocker instead of
  carrying earlier attempts, active time, tranche, exhaustion state, or stop
  trigger forward. The optional guard now rejects contradictory lifecycle
  fields, reports a bounded public-safe marker-validation reason without
  reflecting marker content or filesystem exception details, and treats exact
  marker repair as non-counting coordination work rather than forcing a false
  exhaustion report.
- Scoped the optional SDLC PreToolUse policy to active SDLC runs and removed its
  misleading static status message from the registration, so ordinary tasks no
  longer receive SDLC decisions after the hook's active-run check. Documented a
  validated, non-forced cleanup path for task-owned temporary trees because
  Codex command safety handles forced removal separately from SDLC hooks, and
  aligned the managed-instruction and hook-registration refresh contracts for
  existing installations.
- Hardened `agent-nebius-auth-diagnose` to carry one task-authoritative project
  into every later Nebius-sensitive Bash payload, place exactly one selector at
  the start of the entire outer payload, and retry shape-only hook denials once
  without rediscovery, verification, or setup. Later explicit project choices
  replace the carried selection, conflicting evidence still asks, and mixed
  local/Nebius payloads are split so unrelated local commands remain outside
  the injected auth context.
- Fixed explicit Nebius agent-auth setup after operator deletion of the managed
  service account. A canonical credential whose old account ID receives an
  exact provider-classified `NotFound` now triggers one human-profile-authenticated
  rebootstrap: create or reuse a distinct fixed account, reconcile the exact IAM
  shape, generate and validate one authorized-key credential, make one
  mode-`0600` backup, atomically replace the stale credential, and rebind the
  profile. Permission, authentication, transient, parse, generic `not found`,
  and unclassified failures remain fail-closed, and a failed replacement never
  generates a second key.
- Simplified Nebius agent auth setup to an explicit-only, single-pass workflow
  with no second confirmation or plan digest. The canonical service account now
  joins one tenant-parented group containing exactly project `admin` and tenant
  `viewer`; missing permits are added, extra or duplicate permits fail closed,
  extra or duplicate members also fail closed, and old groups remain separate
  cleanup. The group name now depends only on the immutable project ID hash,
  and the service-account name is fixed to `codex-agent-sa`; the unverifiable
  custom-name option was removed. A broken matching credential may be backed up
  and replaced once during the same explicit invocation only after a classified
  authentication failure; profile-write and transient token errors do not
  rotate keys. Runtime verification now binds both profile identity and the
  project account lookup to the canonical credential, and a healthy setup uses
  one profile token-and-identity probe instead of repeating it. Empty or
  malformed membership IDs now fail closed.
- Fixed Nebius auth reconciliation for newly created groups by accepting the
  CLI's successful empty JSON object as an empty access-permit or membership
  list, while retaining fail-closed handling for unsupported non-empty response
  shapes.
- Fixed Nebius auth quota readiness with fixed tenant `viewer`, which is
  read-only but broader than quota alone, plus a real read-only tenant quota
  list verification call. Tenant write roles stay forbidden.
- Fixed Nebius auth group-membership reconciliation to parse the current CLI
  `memberships` collection, preventing false absence and failed create-conflict
  convergence when the service account is already in the group.
- Refactored Nebius agent auth around one canonical credential parser and a
  generic project-selector runtime contract. Every selected Bash, Python,
  CLI, API, Terraform, or SDK command now receives renewable profile/project/
  credential-file context without a hard-coded executable allowlist or a
  universal bearer token. Added a child-scoped just-in-time token helper with
  bounded idempotent retry, read-only runtime verification that needs no admin
  profile, explicit `blocked-admin-auth` IAM-plan reporting, and true no-op
  profile convergence. Legacy/ambiguous credential identities fail closed;
  setup continues to preserve service accounts and credentials rather than
  deleting or revoking them automatically. Cloud lookup failures now stop
  instead of masquerading as missing resources, create conflicts require a
  successful convergence read, credentials are validated in private
  same-directory temporary files before atomic replacement. Profile-list failures
  and unsupported output now fail closed, while membership reconciliation
  follows every returned page token rather than assuming one page.

- Hardened Nebius auth recovery so correctable selector/profile/environment and
  token-exposure denials explicitly retry without running setup. Added a
  protected one-refresh/one-retry helper for explicitly idempotent operations,
  empty-token failure handling, recursive secret-output policy enforcement for
  wrapped commands, exact helper-name matching, and denial of token-bearing
  transport tracing. Repair-lease issuance now also requires verified basic
  project access, and lease validation rejects noncanonical JSON field types
  without leaking a traceback. Runtime credential validation now shares the
  lease helper's bounded-file contract. Runtime command detection now follows
  supported process wrappers structurally and ignores inert token text or
  Nebius-looking test paths instead of over-injecting credentials, while
  permitting non-output shell comparisons of injected token state.
- Fixed the SDLC `PreToolUse` secret classifier so public Nebius profile,
  project, and credential-file path assignments no longer trigger false
  authentication-policy denials, while all other long Nebius assignments
  remain fail-closed. The agent auth hook now directs ordinary commands through
  its automatically selected profile and reserves direct token minting for the
  exact `/dev/null` verification form.
- Tightened `implement-test` integration-task guidance to require
  long-form service network object maps with empty option objects, matching the
  pre-Compose ownership validator instead of allowing ambiguous list syntax.
- Finalized successful cleanup reports with an accurate no-action result, and
  made a later explicit destroy promote the cleanup stage to PASS instead of
  leaving stale retained-run wording or a NOT_RUN cleanup row.
- Fixed Implement post-integration correction handling so a cleaned
  final wave can append a new isolated correction tail before finalization,
  and clarified that the replacement worker—not the coordinator—must invoke
  `task-recover` so heartbeat and finish ownership bind to the right session.

### Added (earlier entries)

- Added the implicitly invokable `optimize-pytest` skill for safe pytest
  performance measurement, cumulative fixture and collection-cost review,
  focused optimization, like-for-like validation, and evidence-gated
  parallelism, affected-test selection, CI sharding, and performance
  governance.
- Added the implicitly invokable `nebius-grafana-query` skill for bounded
  read-only Nebius Grafana datasource, dashboard, metrics, logs, and available
  trace-tool questions. Added reciprocal trigger evals and a static cross-skill
  contract test that keep MCP setup and authentication repair explicit.
- Added a global remediation-budget contract backed by `troubleshoot` and an
  optional `PreToolUse`/`Stop` hook bundle. After the first failed repair, the
  agent records a stable blocker and distinct remediation ledger in private
  task state, reports failures 1 and 2, and stops after three failed repairs or
  60 active minutes with a complete troubleshooting report. Only an explicit
  user instruction starts another bounded tranche; raw command failures and
  diagnostic experiments do not consume attempts.
- Added project/account/credential-bound local-repair leases for
  unattended Nebius tasks. Leases expire within 24 hours and authorize only
  mode-`0600` correction and exact CLI-profile rebuilding; IAM, credential
  generation or rotation, identity, and hook changes remain excluded from the
  lease and require their separate explicit workflows.
- Added `agent-nebius-auth-diagnose` as an implicitly selectable, read-only
  current-session project discovery and authentication triage skill. It routes
  hook failures without creating or repairing IAM, credentials, profiles,
  selectors, or hooks.
- Added a shared global-context task-state helper with collision-resistant
  session paths, private empty-scaffold initialization, read-only nested
  permission auditing, and an explicit content-preserving permission repair.
  Added `install-skills.sh --refresh-hook-registrations` for targeted replacement
  of a differing registration with the same event/script and identical handler
  list while preserving unrelated `hooks.json` content.
- Added the implicitly invokable `troubleshoot` skill for controlled causal
  investigation and repair across application code, shell scripts, CI,
  installed software, services, containers, networks, storage, and
  infrastructure. The workflow preserves a stable failure contract, separates
  incident stabilization from diagnosis, maintains competing hypotheses and
  discriminating experiments, localizes the earliest divergence, requires
  causal proof before closure, and applies the narrowest durable repair. It
  permits bounded reversible live changes only in confirmed non-production,
  keeps production and unconfirmed targets read-only without exact approval,
  and requires action-specific authorization for destructive, credential,
  IAM, data, public-exposure, deletion, material-cost, and
  material-availability changes. Bundled Python helpers collect sanitized local
  evidence, measure repeated-command behavior and signature clusters, and
  compare known-good and known-bad snapshots with deterministic tests and
  process/trigger evaluation cases.
- Added the explicit-only `implement-test` verifier with a no-flag
  lightweight Implement contract and temporary-fixture profile plus
  opt-in `--create`, `--create --keep`, and idempotent `--destroy` modes for one
  replace-on-create, exactly owned local frontend/API/PostgreSQL fixture. The
  live contract isolates Implement private state, generation-fences
  mutations, digest-pins Compose input, validates exact dual-label runtime
  ownership and loopback/database exposure, derives frontend/API/database and
  restart evidence through fenced helpers, and gates PASS on canonical
  dependency-wave, Git, unchanged-prompt, application, and lifecycle evidence.
  It preserves sanitized reports and lifecycle history and fails closed rather
  than creating a second instance. The deterministic gate also runs the
  verifier's own helper suites, validates the exact folder/frontmatter identity
  and two-command surface, and preserves distinct PARTIAL, FAIL, and
  OWNERSHIP_BLOCKED lifecycle classifications. Live Compose inspection parses
  Docker's documented JSON Lines output as well as single-document output, and
  preserved reports are finalized from lifecycle-owned cleanup results. The
  Docker boundary now rejects every non-allowlisted Compose/build key before
  invoking Compose, locally built images require exact generation-plus-project
  labels, collection holds one lifecycle lease through HTTP/database/restart
  mutations, and an atomically moved deletion tombstone resumes exact cleanup
  after partial filesystem deletion without re-adopting a damaged project.
  Canonical Compose validation now accepts only Docker Compose's injected null
  `command` and `entrypoint` plus empty network `ipam` defaults after strict
  raw-source validation, while continuing to reject authored or non-empty
  runtime/network overrides.
  Reports now use a generation-fenced ordered stage ledger and show stage
  totals, individual tier/wave/runtime outcomes, explicit bounded failure
  analysis, downstream NOT_RUN stages, and the next action. Failure-path report
  synthesis uses the same matrix instead of reducing the run to one overall
  sentence.
- Hardened `sdlc-workflow-test` live cleanup with canonical Docker identity
  deduplication, cumulative idempotent retry reporting, and inspect-proven
  already-absent handling. Replaced Edge/fallback browser reuse with one fresh
  verifier-owned Chrome process group, isolated profile, verification marker,
  marker-gated Computer Use, and exact identity-scoped close behavior.
- Hardened `sdlc-workflow-test` with resumable retained failed/partial
  lifecycles, v4 immutable phase-time Git identity and ancestry-bound canonical
  phase results, structured Computer
  Use readiness state, and a v3
  seven-lane and exact 20-skill evidence contract with identity/head binding,
  explicit lightweight/three-tier/deterministic/safety provenance, owner-local
  assertion artifacts, profile source-schema artifacts, a fail-closed bounded
  evidence collector, canonical phase/handoff assertions, and SHA-256
  verification, plus verifier-derived deterministic and merge-safety profiles
  that live manifests cannot self-assert and strict retained three-tier source
  validation while lightweight claims remain fail-closed; preserved partial semantic
  progress; explicit retained-resource reporting; and fail-closed rejection of
  placeholder or self-attested PASS artifacts. The merge skill is verified by
  explicit-authorization safety evidence only and never by a real merge.
- Added an opt-in real-life profile to `sdlc-workflow-test`: `--create` builds,
  locally ships, and semantically tests an owned task-board GUI,
  Django/Gunicorn API server, and PostgreSQL database through the normal
  Agentic SDLC phases; `--create --keep` retains the exact application; and
  `--destroy` safely removes it. The unchanged no-flag verifier remains the
  default. The new lifecycle includes two-container Compose ownership labels,
  loopback-only dynamic web ports, internal-only PostgreSQL, computer-use GUI
  UAT with API/database correlation and restart persistence, complete sanitized
  reports, resumable fail-closed cleanup, and retained audit reports.
- Completed the Agentic SDLC prompt and execution coordinator with private
  editor-backed prompt creation/history, exact-rename repair, enforced
  initialized-folder scope, hashed worker ownership and interrupted recovery,
  resource-free future-wave replanning, staged secret/private-endpoint gates,
  automatic sequential ephemeral `codex exec` fallback, and generic v2
  Implement/Agentic SDLC outer-worktree leases while preserving the
  public two-command `$sdlc-start` interface.
- Added the explicit-only `sdlc-prepare-execution` phase and private Agentic
  SDLC execution engine for schema-v4 feature integration worktrees,
  deterministic dependency waves, immutable task assignments/results, exact
  Git identity checks, retained worker/merge commits, ff-only promotion,
  non-force cleanup, and disposable real-Git lifecycle coverage.
- Added the explicit-only `worktree` skill for project-scoped monorepo work in
  sibling full-repository Git worktrees based on `origin/main`, with generated
  collision-resistant branch names, preservation of unrelated primary-checkout
  changes, `commit-push` and `create-pr` handoffs, exact merged-PR/head cleanup
  proof, durable private ownership manifests, primary-checkout-only non-force
  cleanup with immutable retry proof, bounded interrupted-setup recovery,
  atomic expected-SHA local-ref deletion, exact-lease remote branch deletion,
  and offline real-Git lifecycle tests.
- Added hook file provenance to `install-skills.sh` hook payload sync so
  source and target hashes are recorded, and differing existing hook payloads
  are backed up before being refreshed under
  `$CODEX_HOME/.install-hooks-state/backups/`.
- Added the `agent-nebius-auth` setup-only skill for bootstrapping and
  repairing Codex Agent Nebius service-account authentication, including an
  idempotent setup script and a `PreToolUse` hook that injects short-lived
  Nebius token environment variables into matching Bash commands without
  returning token material as model context, fail-closed token disclosure
  guardrails, and local hook regression tests.
- Added `docs/agentic-sdlc-design.md` to document the Agentic SDLC
  architecture, requirements/design templates, local run state, hook
  boundaries, MCP role, and skill-by-skill lifecycle.
- Added the Agentic SDLC skill set: `sdlc-create-requirements`, `sdlc-start`,
  `sdlc-gather-context`, `sdlc-create-design`, `sdlc-create-plan`,
  `sdlc-prepare-execution`, `sdlc-tdd`, `sdlc-implement-plan`, `sdlc-validate-codes`,
  `sdlc-unit-tests`, `sdlc-evaluate`, `sdlc-classify-failure`,
  `sdlc-auto-steering`, `sdlc-gui-test`, `sdlc-tui-test`,
  `sdlc-update-documents`, `sdlc-commit`, `sdlc-uat-tests`,
  `sdlc-merge-pr`, and `sdlc-align-specs`. These skills keep committed
  product truth in `docs/requirements.md` and `docs/design.md`, keep execution
  state under `~/.codex/sdlc-runs`, record mid-run prompts in private steering
  state, update project-facing docs from implemented evidence, and model the
  SDLC loop as skill-selected phases rather than a workflow CLI. The SDLC flow
  reuses existing `create-pr` and `review-pr` as PR creation and review
  handoff phases.
- Added SDLC templates for requirements, design, context packs, locked feature
  plans, validation/test/evaluation evidence, local commit evidence, and UAT
  reports, plus state-schema and failure-taxonomy references.
- Added a source bundle for optional Agentic SDLC PreToolUse and Stop hooks
  under `sdlc-start/assets/hooks/`, including shared hook helpers and local
  unit tests for continuation, write-policy, authorization, steering, and
  short-alias behavior.
- Added this `skills/CHANGELOG.md` so reusable-skill release notes live with
  the skills instead of in the monorepo root changelog.
- Added the `align` Codex skill for end-to-end project review and repair passes
  that inspect a codebase broadly before editing, then fix inconsistencies
  across implementation, tests, CI, CLI/help output, documentation, and
  formatting instead of only reporting them.
- Added the `align-skill` Codex skill for reviewing and standardizing Codex or
  Agent Skill folders, including `SKILL.md`, references, assets, scripts,
  official vendor-doc verification, safety guardrails, canonical structure, and
  validation evidence.
- Added the implicitly invokable `app-stack` skill for selecting, reviewing,
  simplifying, modernizing, and coordinating implementation of application
  technology stacks from application archetypes and quality attributes. It
  includes an opinionated Python web profile, explicit required/conditional/
  deferred/rejected decisions, specialist-skill routing, trigger evals, and
  current official vendor references.
- Added the `brainstorm` Codex skill for evidence-first, chat-only ideation
  before implementation, with source priority across the current project
  folder, sibling repo folders, related skills, internal Confluence/Slack/Jira
  sources when available, and official vendor docs.
- Added the `create-learning-course` Codex skill for creating public-safe
  course workspaces, syllabi, lessons, exercises, glossaries, learning records,
  reusable assets, and publication review checkpoints from a learner mission
  and trusted sources, using a mission-led learning model inspired by the
  public teach-skill pattern with explicit redaction and
  sensitive-information guardrails.
- Added the `research` Codex skill for senior-engineer technical due
  diligence on technologies, APIs, RFCs, protocols, architecture patterns,
  products, and feature requirements, with ranked sources, internals,
  operations, limitations, alternatives, and actionable recommendations.
- Added the `design` Codex skill for general software design before
  implementation, covering brownfield and greenfield paths, requirement
  understanding, code/docs inspection, `research`-backed topic and technology
  due diligence, component and architecture design, alternatives evaluation,
  and Codex `/plan` handoff.
- Added the `code-review` Codex skill for strict implementation-quality audits
  of the current branch, local diff, changed files, or provided patches,
  focused on maintainability, abstraction quality, modularity, type boundaries,
  file-size growth, spaghetti branches, and missed structural simplifications.
- Added the `system-design-rules` Codex skill for applying a refined 100-rule
  software system design checklist to architecture proposals, ADRs, design
  docs, API and data model choices, reliability, security, observability,
  performance, cost, migration, and team-ownership decisions before
  implementation.
- Added the `implement` Codex skill for narrow brownfield implementation
  loops that order prompt-derived work as `task-1` through `task-n`, keep one
  write task active at a time, and hand off between fresh Codex sessions
  through private markdown checkpoints.
- Added the `sdlc-workflow-test` Codex skill for safely verifying the Agentic
  SDLC workflow from outside the workflow with required phase-skill discovery,
  hook configuration inspection, disposable PreToolUse and Stop hook fixture
  tests, disposable golden-path guidance, idempotency and failure-loop checks,
  and a report under `~/.codex/sdlc-verification/`.
- Added the `apply-security` Codex skill for security scans, remediation
  plans, safe patching, verification, and explanation across Terraform,
  Kubernetes, Helm, CI/CD, Bash, Python, Java, JavaScript, TypeScript, and Rust
  codebases.
- Added the `attach-ubuntu` Codex skill with a Bash helper that creates or
  reuses a per-project Ubuntu container, mounts the current project at
  `/workdir`, updates VS Code attached-container defaults, bootstraps Ubuntu
  build tools and Python project dependencies inside the container, isolates
  them in a container-specific virtual environment, preserves Git metadata for
  monorepo subprojects, and best-effort opens a new Dev Containers window for
  the running container.
- Added the `commit-push` Codex skill for committing all current feature-branch
  changes with `git add -A`, pushing the branch to `origin`, and reporting
  final worktree cleanliness without opening a pull request.
- Added the `commit` Codex skill for fast local commits on the current branch:
  it stages the complete repository diff with repo-root `git add -A`, runs
  lightweight staged validation, commits with normal hooks, and intentionally
  does not push, create PRs, or participate in Agentic SDLC state.
- Added the `code-info` Codex skill for copy/paste-friendly project code
  metrics, including LOC by language and component, repo size and link,
  test-file counts, CLI command detection, module/package counts, artifact
  sizes, and available coverage artifacts. It supports local folders and
  remote GitHub repositories that are not cloned locally by reading a temporary
  repository archive with local GitHub token discovery when needed.
- Added the `create-pr` Codex skill for branch-safe GitHub PR creation.
- Added the `merge-pr` Codex skill for non-SDLC GitHub PR merging that verifies
  PR metadata, checks, reviews, mergeability, base branch, and head SHA before
  calling `gh pr merge --match-head-commit` without admin bypass.
- Added the `config-codex` Codex skill for bootstrapping public-safe local
  Codex runtime setup, including global `AGENTS.md`, `config.toml` features
  and MCP servers, hooks, task-state layout, read-only custom agents, and a
  design README.
- Added the `global-context-management` Codex skill for keeping complex Codex
  sessions focused and recoverable with durable task state, concise
  parent-thread discipline, bounded read-only subagents, local-only hook
  templates, final risk review guidance, a local-only template validation
  helper, and a skill-local design README.
- Added the `install-grafana-mcp-for-nebius` Codex skill for installing the
  official Grafana MCP server, wiring it into Codex, refreshing a
  Nebius-managed Grafana token file, discovering Grafana datasources, and
  keeping external Grafana static-key setup guarded and optional.
- Added the explicit-only `nebius-audit-log` Codex skill for bounded,
  read-only Nebius Control Plane Audit Logs queries by resource or current
  subject, with a sanitized CLI helper, official Nebius reference notes, and
  fake-CLI unit tests.
- Added skill-local `README.md` files across reusable skills so each skill
  folder has human-facing architecture, workflow, core concept, and file
  responsibility documentation.
- Added the `publish-helm` Codex skill for OCI Helm chart publishing.
- Added the `review-pr` Codex skill for GitHub-backed PR review and
  merge-readiness work.

### Removed

- Removed the legacy `agent-nebius-auth` skill name, `--project-name` setup
  selector, global default-project writes, and runtime fallback to inherited
  project environment/default files/single credential filenames.
- Removed the `onboard-nebius-cxcli` and `release-generator` skills.

### Changed (earlier entries)

- Renamed setup to `agent-nebius-auth-setup` and made it explicit-only. Setup
  now discovers the project from current-session evidence,
  resolves authoritative project metadata before mutation, accepts only
  `--project-id` with an optional tenant assertion, verifies existing
  credential ownership, and supports an optional real dry-run mutation plan.
  Runtime Nebius Bash calls now require exactly one leading
  `CODEX_NEBIUS_PROJECT_ID=<project-id>` selector. Setup sanitizes inherited
  auth variables and uses collision-resistant project-bound groups; the hook
  rejects conflicting profiles, unsafe environment wrappers, indirect process
  launchers, managed-auth unsets, and unsafe local credential files. Exact
  token verification now requires the canonical credential to pass the same
  local safety checks.
- Changed global-context task-state lifecycle ownership: normal startup remains
  lazy, compaction and the first complex prompt create only an empty `0600`
  scaffold below `0700` directories, and the parent agent remains responsible
  for the semantic rolling summary. Unsafe, overlong, dot, and dot-dot session
  IDs now use collision-resistant derived segments, and managed symlink paths
  fail closed.
- Updated `design` to delegate undecided or reconsidered application-stack and
  layer technology choices to `app-stack`, including frontend, API, backend,
  data, asynchronous-work, deployment, and observability decisions, while
  retaining ownership of the complete cross-layer design and `/plan` handoff.
  Designs with an already approved stack now explicitly skip stack reselection,
  and scoped `app-stack` handoffs return to the active design workflow without
  recursive routing.
- Changed Implement worker assignments to the hard-cut v7 schema and
  coordinator state to v4. Dependency-free `standard` workers receive
  240/300-second read-only warning/timeout budgets, while dependent
  `integration` workers receive 360/420-second budgets. Assignments now bind
  implementation steps and end-to-end validation so the assignment plus
  incoming handoff is complete worker context and full-prompt/coordinator-state
  rereads are unnecessary. Assignments embed the exact helper and workspace
  manifest paths needed for startup. Workers make `task-start` their first
  private transition after immediate Git/cwd verification, passing the embedded
  digest unchanged for the helper's authoritative canonical validation instead
  of guessing JSON serialization,
  before incoming-handoff reading or deeper preflight consumes the 60-second
  start budget. The hard cut has no v3 coordinator or v6 assignment
  compatibility path. Worker assignments retain
  immutable default guardrails: workers stay inside their assigned worktree and
  private state; required installed skill instructions/helpers and standard
  local executables are read/execute-only. Workers cannot modify installed
  files, intentionally write unrelated paths, or access network, credentials,
  external services, or live runtimes unless the exact assignment explicitly
  authorizes that action. Task decomposition must also repeat applicable prompt
  and repository constraints in every task's stop context. Mutable task-plane
  v5 now distinguishes queued assignments from explicitly armed worker slots,
  records 30-second worker heartbeats, and exposes a coordinator watch check
  that fails closed when fresh assignment-only workers miss a 60-second armed
  start deadline, exceed their profile-specific read-only/no-file budget, a
  240-second stale heartbeat, or the immutable total worker budget. The live
  verifier stops a stalled disposable run and continues from successful
  workspace validation directly into runtime evidence and report generation.
  It now escalates the profile-specific read-only warning before the hard cutoff and
  forbids background or autonomous heartbeat loops. `task-start` is single-use,
  only in-claim mutations count as progress, and out-of-claim mutations stop as
  `WORKER_SCOPE_VIOLATION` rather than extending worker budgets.
- Changed Implement planned-tail replanning to remove superseded waves
  from the active coordinator index while preserving their blocked private
  history. Final completion and semantic validation now see only completed
  waves plus the replacement schedule, preventing duplicate task ownership
  and impossible cleanup demands after safe pre-resource correction tasks.
- Changed `implement-test --create` planning to require four explicit,
  self-contained verifier task contracts before dispatch, including frontend
  port 80, API-owned idempotent schema setup without bind mounts, and the exact
  strict Compose ownership/allowlist model. Workers no longer need forbidden
  full-prompt rereads to discover runtime constraints.
- Renamed the external workflow verifier skill to `sdlc-workflow-test` across
  its folder, invocation, metadata, ownership markers and labels, Compose
  prefix, reports, tests, and documentation. This is a hard cut: there is no
  alias, compatibility reader, or migration path for retained old-format
  verifier state.
- Changed `sdlc-workflow-test --create`, including `--create --keep`, to
  serialize lifecycle mutation and replace the previous active exactly owned
  three-tier environment through fail-closed cleanup before creating a fresh
  one. Cleanup combines recorded inventory with resources discovered by both
  exact ownership labels; immutable verification-generation fencing covers
  every later helper mutation and holds the lifecycle lock through each owned
  Compose action. Ambiguity or stale generations block mutation so multiple
  live stacks are not intentionally started; the no-flag invocation remains
  lightweight and does not create or inspect a Docker/browser application.
- Changed standalone `sdlc-workflow-test --destroy` to leave all browser tabs
  untouched and treat recorded tab state as audit metadata only, while retaining
  exact project, lifecycle, Git, verification-ID, Compose, and dual-label
  ownership checks before deleting verifier-owned application resources.

- Hardened `sdlc-workflow-test` Computer Use verification with just-in-time
  capture gates before GUI evaluation and UAT, unlocked-session checks unless
  locked Computer Use is explicitly enabled, visible foreground current-Space
  window requirements, accurate pre-navigation
  `ENVIRONMENT_DEFECT` reporting, actionable retained-runtime guidance, and a
  hard stop on further Computer Use calls after a hang or shared-service
  response loss. Default cleanup now fails closed as resumable
  `CLEANUP_FAILED` when the unhealthy service prevents safe dedicated-tab
  closure.

- Tightened the Agentic SDLC three-tier verifier so keep mode rejects a recorded
  closed browser tab, reports retain the exact custom verification root in the
  destroy command, migration evidence is mandatory, GUI artifacts must be
  recognizable PNG or JPEG files, the readiness matrix includes the harness,
  PASS requires a non-empty all-passing validation set, and per-run reports
  record validation commands, truthful retention state, and issue/fix guidance.
  Validation records reject named secret arguments, authorization headers,
  user-password flags, and credential-bearing URLs before persistence. Clean
  baseline identity can be recorded before promotion so failed runs no longer
  lose their known starting SHA in the report.
- Hardened the opt-in Agentic SDLC three-tier harness after a real application
  run: managed prompt rendering now preserves canonical starter identity and is
  covered by real intake, public base-image pulls use a bounded owned Docker CLI
  config, runtime inventory verifies explicit web/database Compose roles,
  computer-use preflight requires a capturable browser state, and UAT failures
  update the sanitized environment report. The SDLC PreToolUse hook now applies
  dangerous-shell matching only to Bash payloads, with regression coverage for
  harmless Dockerfile command text in patches.
- Enforced one never-reused worker session per implementation task in both
  Implement and Agentic SDLC, added immutable digest-bound dependency
  handoffs with structured prior-wave/prior-batch evidence, and made both
  workflows' capacity batches authoritative. Agentic worker authorization now derives
  identity from `CODEX_THREAD_ID` instead of caller-supplied session tokens;
  every older execution schema fails with `WORKFLOW_UPGRADE_REQUIRED`; there
  is no legacy read path or compatibility shim.
- Aligned the `worktree` contract with its implementation and current official
  docs: ownership state now explicitly follows fetch preflight but precedes
  managed branch/worktree creation, the Unix/Python and authenticated GitHub
  CLI prerequisites and cooperative-lock boundary are documented, and cleanup
  references the `gh pr list` command it actually uses. New generated names use
  a constant public-safe prefix instead of copying a potentially confidential
  repository-relative project scope into local and remote branch identities.
- Aligned `sdlc-workflow-test` with the completed coordinator: deterministic
  capability-level prompt/execution/worktree/hook regressions, required
  source-installed parity, a composed nested managed-outer lease test,
  verifier self-tests, private v1 live-evidence ingestion, and fail-closed
  PASS/PARTIAL/FAIL readiness reporting. Hardened the verifier against
  symlinked, broad, or unowned verification roots; unowned or remote-backed
  disposable repositories; malformed or wrong-path hook registration;
  misclassification of Codex-managed hook-state metadata;
  installed-root, hook-payload, and report-path redirects; invalid UTF-8;
  synthetic no-change live PASS; lane-path/schema drift; skipped or colorized
  test-output false passes; and private or out-of-scope paths deleted before
  the final evidence head.

- Refactored Agentic SDLC entry and steering around two explicit public
  `sdlc-start` actions: idempotent `workspace init [project-folder]` and
  prompt-bound `run <prompt-ref-or-file>`. Private managed prompts,
  immutable revisions, exact-once steering linkage, prompt-bound Stop
  continuation, terminal rerun semantics, non-Git greenfield identity, and
  fail-closed unfinished legacy handling now preserve user prompt history
  without adding a public workflow CLI or coupling to `implement` state.
- Refactored Agentic SDLC end to end around task-level parallelism: locked plans
  now define stable `TASK-*` dependencies, write claims, and conflict domains;
  TDD and downstream evidence use a persistent integration checkout;
  `sdlc-implement-plan` dispatches one fresh agent/branch/worktree per safe task
  and integrates waves in stable order; `sdlc-commit` seals and exactly
  fast-forwards the unchanged project branch. Registered external worktrees now
  remain under hook policy, unsafe resources are retained, unfinished schema v1
  fails closed without a migration shim, and the verifier covers scheduler,
  real-Git, registered-worktree, recovery, and golden-path behavior.
- Composed `worktree` and `implement` with fail-closed private lifecycle
  coordination: nested task workers now base on and promote only to the exact
  managed outer worktree branch, declare and clean internal resources per wave,
  retain the outer lease through final alignment, and block outer publication
  or removal until release. `worktree` push and PR handoffs now use resumable
  action-bound reservations to close check-to-mutation races. Added strict
  scope containment, interruption recovery, malformed-state blocking, and
  composed offline real-Git coverage without adding public commands or legacy
  migration/force-clear paths.

- Changed hook installation status output to render nonzero `updated` file
  labels in bold green on interactive terminals, including the per-source and
  summary lines; non-interactive and `NO_COLOR` output remains plain text.
- Hardened `agent-nebius-auth` runtime policy so authenticated status and log
  commands can use ordinary `echo`/`printf`, strict-mode setup, non-secret
  exports, and scoped `env` wrappers without false disclosure denials, while
  executable token minting, token-variable output, tracing, and full
  environment dumps remain fail-closed. Generated wrappers no longer resemble
  literal Nebius secret assignments to sibling policy hooks, manual token
  verification is restricted to one agent-profile command whose sole stdout
  destination is `/dev/null`, and troubleshooting now distinguishes local hook
  policy failures from actual credential or project-access failures before any
  repair or browser-auth decision.
- Changed `agent-nebius-auth` to grant its custom Codex Agent group the
  project-level Nebius `admin` role by default instead of `editor`; the
  existing `--role` override remains available for explicitly narrower setups.

- Refactored the explicit-only `implement` from sequential
  execution-plane v1 into a resumable coordinator/worker v3. One unchanged
  `run <prompt-ref-or-file>` now builds deterministic dependency
  waves from locked write claims and conflict domains, dispatches isolated
  full-repository worktrees in capacity-sized batches, verifies one reviewed
  direct-child commit per worker, integrates task branches in stable order,
  promotes only by verified fast-forward, and cleans reachable temporary
  resources without force. Shared specs/docs remain coordinator-owned;
  failures retain recovery state without mutating the project branch; and
  unfinished v1 runs fail closed with `WORKFLOW_UPGRADE_REQUIRED` without a
  compatibility path.

- Refactored the explicit-only `implement` to two public actions:
  idempotent `workspace init [project-folder]` and retry-safe
  `run <prompt-ref-or-file>`. Initialization creates a starter only
  when needed and preserves all prompt/run history; running privately creates,
  continues, or reconciles immutable revisions while implementing one task per
  fresh session. Stable prompt filenames are ordered in command output by
  private `last_invoked_at`, and users never supply internal IDs.
- Added a durable per-task execution plane to `implement`: the Skill now
  atomically claims one dependency-ready task in planning, requires and hashes a
  complete plan and queue before authorizing product edits, requires a clean
  claim-time Git baseline, validates exact changed-path and commit evidence,
  rejects multiple task commits, retains all recovery-session participants,
  preserves reconciliation-safe completed checkpoint digests, enforces a
  bijection across completed tasks/checkpoints/stopped planes, and requires a
  distinct runtime Codex session before every other task in the scope.
- Extended `implement` with same-prompt steering and incremental
  specifications without adding a public command. Accepted edits are immutable
  ordered revisions with private dispositions; implementation-time steering is
  queued without changing the locked plane and is reconciled in the next fresh
  session. The workflow now normalizes stable `TI-REQ-nnn` requirements before
  task creation, records just-in-time `TI-DES-nnn` designs, and validates
  byte-preserving managed regions in project `docs/requirements.md` and
  `docs/design.md` inside the affected task's single commit. Agentic SDLC
  ownership and unsafe paths, markers, mappings, or document-envelope drift
  fail closed.
- Lightened all repo-owned runtime `SKILL.md` files by replacing the repeated
  long learning-loop section with a concise equivalent, and moved detailed
  command, checklist, and standards material from `align`, `align-skill`,
  `create-pr`, `review-pr`, and `terraform` into on-demand `references/`
  files while preserving each skill workflow and validation contract.
- Updated `brainstorm` to route unresolved recommendation-changing source
  conflicts through a bounded `research` pass, and strengthened `design`,
  `implement`, and Agentic SDLC design/plan/implementation skills to
  prefer vertical end-to-end slices for serial multi-layer application work,
  with verifier coverage for the new SDLC template and phase contracts.
- Aligned downstream Agentic SDLC skills with the vertical-slice architecture:
  context packs now capture layer-boundary facts, TDD and unit-test phases
  carry planned slice coverage, validation records locked-slice boundary
  checks, evaluation records end-to-end slice observation, documentation
  requires evaluated slice evidence for multi-layer behavior, and
  `sdlc-align-specs` checks the slice across specs, plans, tests,
  implementation, docs, and evidence.
- Hardened `implement` so complex sequential loops explicitly require
  per-task context gathering, `design` routing for non-trivial choices, a short
  implementation plan before edits, and handoff fields for context, design,
  plan, validation, review, fixes, and `$commit` evidence; added a local static
  smoke test for the workflow contract.
- Deduped and shortened `global-context-management/SKILL.md` so the runtime
  skill load keeps one canonical task-state section and one canonical
  delegation/lifecycle section while preserving the existing validators and
  subagent authorization contract.
- Relaxed `global-context-management` read-only subagent delegation wording so
  a user-enabled local hook policy request is treated as sufficient current-turn
  authorization when the runtime and active instructions permit delegation. The
  parent agent should dynamically spawn useful targeted read-only helpers
  without asking for another user prompt only because the original prompt did
  not mention subagents.
- Changed hook payload installation so selected source bundles refresh
  differing existing hook files by default after backup, while hook
  registration is preflighted before payload sync and still preserves existing
  `hooks.json` entries unless `--replace-hooks-json` is explicitly set.
- Aligned `publish-helm`, `publish-image`, and `publish-release` project-local
  shell helper templates with their canonical doer scripts: generated helpers
  now use `--mode prep|publish|verify`, require explicit `--tag`, reject the
  old `--prep`/`--publish` interface, keep setup defaults overridable by flags,
  include artifact-specific verify modes, and check duplicate release tags before
  the branch-sync fetch can alter local tag refs.
- Hardened `publish-release`, `publish-image`, and `publish-helm` so release
  prep and publish phases must start from a clean, synced default branch; prep
  now creates and pushes `release/<tag>` from that branch, and the old
  non-default-branch publish escape hatch fails fast.
- Refreshed `align-skill` against current official OpenAI Codex skill guidance,
  separating the portable `SKILL.md` minimum from this repository's stricter
  source-owned skill structure, clarifying optional upstream
  `agents/openai.yaml` versus required repo policy, documenting optional
  `references/`, `scripts/`, `assets/`, and repo-local `evals/` surfaces, and
  updating the OpenAI metadata template. The repo standard preserves
  `agents/openai.yaml` for every source-owned skill so invocation policy and
  interface metadata stay reviewable.
- Updated `align-skill` so every target skill alignment must apply
  `code-review` in review-only mode and `apply-security` in advisory or scan
  mode before claiming the target is aligned, with report templates recording
  fixed, deferred, skipped, incomplete, or blocking review-lane findings.
- Tightened `brainstorm` source gathering so source-ranked context must be
  relevant to the exact topic, question, or problem statement and limited to
  information that can answer the question, resolve the challenge, close a
  named gap, or change the recommendation.
- Hardened `config-codex` laptop setup so existing `AGENTS.md` and
  `config.toml` are treated as merge targets by default, exact template checks
  are explicit audit modes, default validation rejects empty or stale managed
  `AGENTS.md` blocks, and reviewed hook payload sync backs up differing
  existing hook files before refreshing them from source.
- Enhanced `align` into a changed-scope post-change quality gate that
  coordinates mandatory cross-code validation, `code-review`, `linter`,
  `apply-security`, and focused test/build lanes while keeping safe-only
  remediation, incremental scope expansion, and explicit approval for risky
  security or public-contract changes.
- Expanded `code-review` from strict structural implementation-quality review
  into a neutral, evidence-based findings-first review skill that also covers
  bugs, regressions, meaningful test gaps, reliability and operations risk,
  security-adjacent implementation issues, owner-review needs, and severity
  decisions while preserving boundaries with `review-pr`, `align`,
  `apply-security`, and `system-design-rules`.
- Hardened `implement` into an explicit-only sequential implementation
  loop where each task session validates the active task, runs `code-review`,
  fixes scoped findings, commits through `$commit`, records review and commit
  evidence in the private handoff, stops, and hands the markdown context to the
  next fresh Codex session.
- Changed `apply-security` to implicit invocation so it can act as a general
  security adviser during design, implementation, review, and validation
  sessions, while keeping patching constrained to authorized low-risk
  remediations.
- Clarified that `align` coordinates the `apply-security` security lane by
  resolving and reading the `apply-security/SKILL.md` contract directly when it
  is absent from the initial skills list because of budget, installation, or
  discovery limits.
- Refined `align` wording so its child-skill coordination, mandatory
  `apply-security` lane, and high-risk security approval boundaries are clearer
  and less repetitive.
- Clarified that `align` separates active changed scope from unrelated dirty
  worktree files and reports unrelated changes instead of silently treating
  them as alignment scope.
- Extended `agent-nebius-auth` runtime injection for long-running Bash commands
  by exporting `NEBIUS_AUTH_CREDENTIALS_FILE`, defining a
  `nebius_refresh_token` Bash helper through a restricted temporary `BASH_ENV`
  file for child Bash processes, denying common nested environment dumps, and
  documenting the credential-file or per-operation refresh pattern for raw
  Nebius API calls.
- Fixed `nebius_refresh_token` so every refresh clears existing token
  environment variables before invoking the Nebius CLI profile token command,
  preventing later refreshes from reusing a stale `NEBIUS_IAM_TOKEN`.
- Hardened `install-grafana-mcp-for-nebius` local config checks so an existing
  Codex MCP server that points at a byte-identical source or installed wrapper
  copy is treated as matching state instead of a replacement-required
  mismatch.
- Hardened `install-grafana-mcp-for-nebius` token safety so the Nebius wrapper
  refuses external Grafana URLs, config checks redact token-like MCP fields,
  arbitrary byte-identical wrapper copies are not trusted, shell startup scans
  block persisted token exports, and token refresh intervals must stay below
  the Nebius token lifetime.
- Aligned `install-grafana-mcp-for-nebius` metadata and trusted source-wrapper
  checks so project/resource query prompts use PromQL-compatible datasource
  wording and source checkouts are recognized by skill-relative path rather
  than a user-specific repository path.
- Expanded `install-grafana-mcp-for-nebius` usage docs with a bounded
  datasource-discovery, label-discovery, and project/resource metric-query
  workflow for Nebius-managed Grafana.
- Simplified `install-grafana-mcp-for-nebius` usage prompts around
  user-facing Grafana questions, added a redacted MK8s GPU usage example, and
  documented the Codex-to-MCP-to-Grafana query flow.
- Updated `brainstorm` so major design or architecture decisions consult the
  installed `design` and `system-design-rules` skills as advisory context when
  accessible while keeping brainstorming chat-only until the user asks to
  switch workflows.
- Set `create-learning-course` to explicit-only invocation because course
  creation can create or revise many local files.
- Tightened the `design` skill so topic, feature-requirement, architecture,
  product, standard, and technology due diligence routes through `research`
  when that skill is available, leaving `design` focused on synthesis,
  alternatives, and `/plan` handoff.
- Extended the `design` skill so standard, deep, architecture-heavy, or
  hard-to-reverse solution designs apply `system-design-rules` as an advisory
  checklist before final `/plan` handoff while leaving checklist-only reviews
  owned by `system-design-rules`.
- Strengthened `sdlc-create-design` with the same phased design discipline used
  by `design` while preserving Agentic SDLC ownership of `docs/design.md`: it
  now records existing-system evidence, selected and rejected options,
  implementation boundaries, validation/test/evaluation plans, rollout,
  rollback, and context-gap routing before a feature can move to planning.
- Strengthened `sdlc-validate-codes` so mechanical build/lint/type/import,
  dependency, and configuration checks are followed by `code-review` in
  review-only mode; blocking review findings now keep the feature out of the
  `validated` state and route repair to the responsible SDLC phase.
- Extended the Agentic SDLC requirements, start, evaluation, and UAT skills
  with an optional Live Experiment Environment contract so users can provide a
  confirmed non-production or disposable target, safe connection references,
  allowed actions, reset instructions, approvals, and evidence limits for later
  agent experiments without storing secret values.
- Updated the `research` skill source order so organization-tied research
  searches internal Slack and Confluence sources through available connectors
  first, uses MCP or app-tool access for internal systems when connectors are
  unavailable, verifies technical claims with official vendor or authoritative
  external sources, and labels organization-specific guidance separately from
  vendor facts and industry practice.
- Simplified `install-skills.sh --install-all-hooks --register-hooks` output
  into a single per-source `Hooks status` report and only shows the restart and
  trust warning when hook files or registrations changed.
- Simplified `agent-nebius-auth` setup inputs so operators pass `--tenant-id`
  plus exactly one project selector, either `--project-id` or
  `--project-name`; the setup script now resolves the missing project metadata
  through Nebius project lookup and fails fast when both selectors are passed.
- Aligned the `config-codex` global `AGENTS.md` template with the compact live
  Codex policy and synced mirrored prompt-hook delegation wording across
  `config-codex` and `global-context-management` validation.
- Added bounded same-workspace prior task-state candidate discovery to the
  `global-context-management` prompt hook and mirrored `config-codex` hook
  template, exposing candidate paths only while keeping historical task-state
  contents out of model context and preserving the current session
  `current.md` as the write target.
- Hardened `global-context-management` and mirrored `config-codex` guidance so
  parent agents must close every spawned subagent handle that is completed or
  no longer needed before finalizing when close controls are available, and
  must report any unavailable or failed cleanup instead of leaving helper
  sessions open silently.
- Strengthened `global-context-management` and `config-codex` task-state
  guidance so `$CODEX_HOME/task-state/<workspace>-<hash>/<session-id>/current.md`
  is documented, templated, and hook-advertised as a compact rolling summary
  rather than an append-only transcript.
- Reworked the root `README.md` with a short table of contents and a complete
  grouped skill catalog covering every live source skill, its invocation
  policy, and a concise description.
- Hardened `align-skill` authoring guidance and validator coverage for current
  OpenAI Codex skill metadata: `agents/openai.yaml` is documented as optional
  upstream but required by this repository's source-skill convention, the
  OpenAI metadata template now includes invocation policy, and validator tests
  cover wrong metadata paths plus explicit-only policy derived from `SKILL.md`.
- Added explicit `agents/openai.yaml` invocation policies across all source
  skills: operational setup, commit, PR, merge, publish, security, code-info,
  container, Grafana MCP, `sdlc-workflow-test`, and every `sdlc-*` workflow
  skill now disable implicit invocation, while the remaining non-SDLC skills
  opt in to implicit matching. The Agentic SDLC Stop hook now emits explicit
  `$sdlc-start` continuation prompts, and the skill-structure validator checks
  invocation policy drift.
- Updated the `config-codex` global `AGENTS.md` template to include compact Git
  workflow defaults, explicit implicit-skill invocation policy, narrower
  mutating skill-script permission wording, and a broader changed-surface
  `$align` rule for code, config, and documentation changes.
- Hardened `agent-nebius-auth` setup idempotency so Nebius profile
  create/update restores the previously active human/admin CLI profile, setup
  serializes global profile mutations, agent service-account profiles are not
  treated as human/admin IAM repair sessions, and fake Nebius CLI regressions
  cover profile drift on rerun, effective `NEBIUS_PROFILE` selection,
  interrupted profile creation, and concurrent setup.
- Changed `agent-nebius-auth` so the setup script no longer writes an inline
  Codex hook block to `$CODEX_HOME/config.toml`. The unsupported
  `--install-hook` flag now fails fast and points operators to the canonical
  `install-skills.sh --install-hooks agent-nebius-auth/assets/hooks
  --register-hooks` path for payload sync and `hooks.json` registration, while
  setup records the selected project under `~/.nebius` for the generic hook to
  read locally.
- Removed the installer-side `agent-nebius-auth` inline `config.toml`
  migration cleanup. The canonical path is now fail-fast setup plus root
  installer hook sync/`hooks.json` registration only; stale inline hook entries
  are rejected before hook files or `hooks.json` are changed and must be removed
  manually instead of being migrated.
- Added a skill-local `agent-nebius-auth/README.md` with the setup-only
  workflow, installer-managed hook registration, runtime hook behavior,
  idempotency checks, and validation commands.
- Clarified `publish-helm` required release inputs so callers must provide an
  explicit tag and publish destination or be asked for them, documented the
  OCI repository base versus provider registry-ID workflow split, and made
  verify mode fail fast without requiring local chart files.
- Realigned the `publish-helm` setup helper template with the maintained
  chart-local helper behavior for prerelease tags, branch pushes, dependency
  validation, fallback changelog notes, and explicit missing-input diagnostics.
  Generated helpers now show help and argument errors before Helm/Python
  readiness checks.
- Added an explicit `install-skills.sh --replace-hooks-json` opt-in for hook
  registration cleanup so normal `--register-hooks` preserves hand-written
  entries while the intentional clean-reset mode backs up and replaces
  `$CODEX_HOME/hooks.json` from the selected source manifest or manifests.
- Added a hook-registration guardrail that refuses multiple registrations for
  the same hook event and Python hook filename, preventing stale entries such
  as duplicate `Stop` hooks for `stop_sdlc_continue.py` from being merged.
- Standardized the `agent-nebius-auth` hook payload under
  `agent-nebius-auth/assets/hooks/` so `--install-all-hooks` discovers and
  registers it with the other reviewed hook bundles.
- Relaxed the Agentic SDLC PreToolUse write-target policy so file targets are
  no longer blocked by path, including outside-repo files, credential
  directories, Codex runtime files, global `AGENTS.md`, locked SDLC plans, and
  private SDLC state. Ordinary outbound network commands are allowed while
  secret-bearing payloads, dangerous shell patterns, and guarded Git/GitHub
  actions remain blocked.
- Packaged the Agentic SDLC hook helper library with `lib/__init__.py` and
  explicit `lib.*` imports so direct script execution and Pyright/Pylance
  import resolution stay aligned.
- Refactored `publish-helm`, `publish-image`, and `publish-release` from
  generator-first guidance into doer-first release skills that can run setup,
  prep, publish, or complete end-to-end flows from the current project folder.
- Added deterministic skill-owned publish helper scripts for Helm charts,
  container images, and GitHub Releases, including strict clean-worktree checks,
  tag normalization, duplicate tag prevention, changelog release-section
  validation, upstream push setup, and artifact-specific publish verification.
- Hardened the skill-owned publish helpers so rerunning prep for an existing
  unreleased tag section merges new `Unreleased` bullets into that section
  instead of clearing them.
- Hardened publish helper scripts and setup templates to reject prep on the
  default branch and push feature branches explicitly to `origin`.
- Updated Helm chart prep to include generated dependency lock/archive outputs
  in the release-prep commit when `helm dependency update` creates them.
- Aligned the Helm setup helper template with the canonical doer so generated
  project-local helpers build or update chart dependencies before linting.
- Clarified `publish-helm` chart-version ownership so `Chart.yaml` updates are
  release-prep changes that must be merged before the publish/tag phase, with
  publish helpers now pointing mismatched versions back to prep.
- Fixed Helm release prep to avoid passing ignored generated chart archive
  directories to `git commit` when no dependency archives are staged.
- Added image publish workflow tag ancestry validation and removed shallow
  history from release publish ancestry checks.
- Aligned `merge-pr` with GitHub merge-queue behavior by using the no-strategy
  `gh pr merge --match-head-commit` path for merge-queue branches instead of
  treating a ready queue as an admin-bypass case.
- Expanded `docs/agentic-sdlc-design.md` with an explicit SDLC workflow
  verification procedure, including quick preflight usage, full disposable
  golden-path testing, report status interpretation, and fix/rerun policy for
  `sdlc-workflow-test`.
- Hardened `sdlc-workflow-test` hook fixture execution so subprocesses disable
  Python bytecode writes and do not create `__pycache__` artifacts in skill
  source folders.
- Aligned `global-context-management` and `config-codex` local setup guidance
  to syntax-check rendered hooks without bytecode writes, and clarified that
  installable global-context hook bundle sync is owned by `config-codex`.
- Strengthened `sdlc-workflow-test` design-contract preflight so it verifies the
  Agentic SDLC design document includes the workflow verification procedure and
  report path, not only the core SDLC lifecycle terms.
- Updated `align` so alignment decisions first synthesize the active thread,
  relevant Agent Memory, and durable task-state or workflow state files, while
  treating those sources as leads that must be verified against current
  repository or runtime evidence before safe fixes.
- Clarified `sdlc-commit` boundaries so ordinary local commits use `commit`
  and publish commits use `commit-push`; `sdlc-commit` remains Agentic
  SDLC-only.
- Tightened `create-pr` so dirty PR work runs safe formatting, whitespace,
  lint, build, and focused test checks before `git add -A` and commit, waits
  for local tests to finish, and uses `git fetch origin` plus
  `git merge --no-edit origin/<base>` before PR creation so branches receive
  the latest base updates without rewriting history. Pushing now uses explicit
  refspecs, and available GitHub checks must reach a terminal state before the
  PR is reported ready.
- Relaxed `global-context-management` subagent guidance so, after a prompt or
  user-enabled local hook policy authorizes delegation, Codex should choose
  useful targeted read-only helper roles instead of waiting for the prompt to
  name them, while still treating runtime tool availability and active
  instructions as hard gates; `SKILL.md` now also has explicit stateful
  workflow sections for inputs, required reads, writes, idempotency, failure
  handling, must-not rules, process, and completion criteria.
- Aligned optional hook-assisted subagent delegation so the opt-in policy
  template is enabled, hook context explicitly asks the parent Codex agent to
  dynamically spawn useful read-only helpers, the local idempotency preflight
  flags present-but-disabled policy files, and docs keep hook-direct tool calls
  out of scope.
- Updated `config-codex` output guidance so local setup runs report aligned,
  not-aligned, and locally blocked surfaces explicitly, including exact manual
  out-of-band remediation steps when a PreToolUse or permission guard blocks a
  safe patch, and added disposable fixture coverage for local idempotency
  policy-file edge cases.
- Hardened the Agentic SDLC verifier path resolution so installed skill copies
  can locate the repo design doc when checking the current checkout.
- Renamed SDLC-only workflow skills and the coordinator to `sdlc-*` names, and
  made their front matter descriptions start with
  `Use only as part of the Agentic SDLC workflow;` so tool discovery separates
  SDLC phases from ordinary commands and general-purpose skills.
- Hardened the Agentic SDLC Stop hook source so continuation prompts emit
  `sdlc-start` and canonical `sdlc-*` next-skill names, normalize short
  phase aliases only as input, and recognize pause or PR-control steering such as
  `Pause after the current feature. Do not create a PR.`
- Allowed the Agentic SDLC PreToolUse hook source to write
  `$CODEX_HOME/task-state` files so `global-context-management` can persist
  session-scoped continuity notes while unrelated `$CODEX_HOME/hooks` writes
  remain blocked.
- Updated `install-skills.sh` with an explicit
  `--install-hooks <source_hook_dir>` option that copies hook files from a
  selected hook source directory into `${CODEX_HOME:-$HOME/.codex}/hooks`,
  keeping runtime hook sync separate from normal skill installation and from
  `hooks.json` trust decisions.
- Added `install-skills.sh --install-all-hooks` to install every reviewed
  skill-owned hook bundle from `*/assets/hooks` under the source skills folder,
  with destination collision checks and idempotent unchanged reporting for hook
  files.
- Extended `install-skills.sh` hook installation with an explicit
  `--register-hooks` option that semantically merges source `hooks.json` or
  `hooks.json.template` registrations into `$CODEX_HOME/hooks.json`, preserving
  existing hook entries and backing up the file before changes.
- Added an idempotent, report-only hook drift summary to `install-skills.sh`
  that lists extra installed hook files and `hooks.json` registrations not
  present in the selected source manifests, with manual cleanup guidance
  instead of automatic deletion.
- Aligned `config-codex` idempotency checks with the current local setup model:
  exact global `AGENTS.md` parity when requested, required global hook
  registrations as a `hooks.json` subset, and required public-safe MCP servers
  while preserving extra workflow hooks and machine-specific MCP entries.
- Strengthened `global-context-management` wording so authorized read-only
  subagents are preferred for useful read-heavy sidecar work when the prompt or
  local hook policy authorizes delegation and the current runtime permits it.
- Updated `align-skill` with an optional stateful-workflow profile for
  state-machine skills that manage local state, locked plans, evidence,
  continuation, retries, or failure routing, including a reusable template and
  `--profile stateful-workflow` validator support.
- Clarified the `align-skill` README definition of stateful workflow skills,
  including when to use the profile and a concise SDLC coordinator example.
- Updated `create-pr` and `review-pr` with Agentic SDLC handoff guidance so
  they can read local SDLC evidence when invoked in that workflow while
  preserving their general PR behavior.
- Hardened `sdlc-start` so coordinator reruns resume from explicit
  checkpoints, repair partial pointer writes from the newest complete
  checkpoint, avoid duplicate history on unchanged resumes, and keep locked
  plans append-only by superseding instead of editing in place.
- Documented the runtime hook authorization handoff for Agentic SDLC:
  `sdlc-commit`, `create-pr`, and `sdlc-merge-pr` now write short-lived local
  authorization files under the active run before guarded Git actions, and
  `sdlc-start` state schema records the `permissions/` directory contract.
- Clarified hook ownership boundaries: non-SDLC global-context hooks own
  `SessionStart` and lightweight `UserPromptSubmit` context, while Agentic
  SDLC uses only separate `PreToolUse` and `Stop` hooks.
- Tightened global-context hook rules so `SessionStart` is limited to stable
  global context and `UserPromptSubmit` is limited to lightweight prompt-time
  hints, with no SDLC routing, requirements parsing, workflow skill selection,
  run-state creation, or large-document injection.
- Reduced global-context hook payloads so `SessionStart` and `UserPromptSubmit`
  no longer repeat detailed workflow or subagent lifecycle instructions already
  owned by `global-context-management`.
- Hardened `apply-security` validation guidance so lockfile maintenance,
  cache/build directory writes, external registry submissions,
  package-manager auto-install behavior, and live-credential checks require
  explicit scope and safety review.
- Updated `align-skill` so each alignment run captures evidence-backed,
  public-safe reusable learnings back into the target skill's local source
  materials before completion, and reports any source updates that were skipped.
- Updated `align-skill` so it can be triggered as a helper for hardening
  scaffolded or draft skills and applies safe, secure, fast authoring guidance
  without replacing `skill-creator` for initial scaffolding.
- Updated `align-skill` to recognize optional `evals/` folders for reusable
  trigger or quality-evaluation prompts, matching the existing `helmchart`
  trigger-eval convention, and added a validator self-test for the `evals/`
  acceptance plus unknown-folder warning behavior.
- Added a standard `## Learning Loop` rule to every reusable skill so durable,
  public-safe, evidence-backed learnings can be captured by the task skill that
  is already loaded, and taught `align-skill` validation to enforce the rule on
  target skills while preserving read-only and report-only task contracts.
- Tightened the `code-info` skill contract so invoking it is explicitly
  read-only information gathering: it reports from existing files only and does
  not edit, format, build, test, install, generate coverage, or stage files.
  Its helper also disables Git optional locks for Git inspection commands.
- Expanded `install-grafana-mcp-for-nebius` with a Nebius-managed Grafana
  token-refresh wrapper, Codex registration examples that launch the wrapper,
  and clearer tenant/project input guidance. The default path now avoids
  Nebius static-key and service-account setup unless the user explicitly asks
  to connect external Grafana to Nebius read endpoints.
- Hardened `install-grafana-mcp-for-nebius` for repeated laptop runs with an
  idempotent setup contract, check/apply local-config helper, managed shell
  defaults, check-before-add Codex MCP registration, and no duplicate
  static-key issuance unless rotation is explicitly requested.
- Aligned `install-grafana-mcp-for-nebius` with the current Grafana MCP docs
  and the latest released/Homebrew binary behavior: the wrapper now prefers
  token-file auth when supported, falls back to startup-only inline token auth
  for released binaries that lack token-file support, and the config helper now
  reports mismatched existing Codex MCP servers instead of silently reusing
  them.
- Minimized the global AGENTS template to durable always-on policy, moved
  detailed workflow guidance back to skills, preserved the explicit `$align`
  post-edit rule, and shortened high-impact skill descriptions so implicit
  routing front-loads trigger keywords.
- Tightened `config-codex` idempotency guidance so existing laptop
  `AGENTS.md` and `config.toml` files are inspected before backup or patching,
  template-only config settings are not backfilled on already working setups,
  and a read-only local preflight can verify that no changes are required.
- Clarified that `commit-push` always commits the whole Git repository from
  the Git root with `git add -A`, regardless of the service, package, chart, or
  project directory where the agent starts. Project-folder, current-directory,
  and pathspec-limited staging remain out of scope for this skill.
- Tightened `commit-push` so remote branch refresh uses the full
  `refs/heads/<branch>:refs/remotes/origin/<branch>` refspec and staged
  validation can repair small mechanical whitespace blockers, such as trailing
  whitespace or an extra blank line at EOF, before committing. Conflict markers,
  unresolved conflicts, broad formatter churn, semantic changes, dependency
  updates, and branch divergence still stop the workflow.
- Expanded the `nebius` skill's VPC networking guidance with the current
  Nebius network-pool/subnet model: explicit subnet CIDRs use
  `use_network_pools=false`, inherited subnets do not own every displayed
  status CIDR, subnet suggestions must account for explicit peer subnets and
  live allocations, existing-network out-of-parent CIDRs must extend an
  attached compatible private pool first, and new-network pool choices should
  hide assigned or empty private pools.
- Aligned `global-context-management` subagent guidance around the configured
  `max_threads = 16` budget: use `repo_mapper` and `test_strategist` early only
  when useful, close helpers after consolidation, and reserve `risk_reviewer`
  for near-final review of non-trivial or risky changes.
- Clarified `global-context-management` subagent fallback guidance so, when
  delegation is already authorized and useful but controls are not visible,
  agents first use `tool_search` to look for deferred multi-agent/subagent tools
  before reporting delegation unavailable.
- Clarified the `global-context-management` and `config-codex` contracts so
  subagent delegation is described as runtime- and instruction-dependent,
  noisy parent-thread output is called out as the main context-growth risk, and
  hook prompts now provide a narrow-read fallback when subagents are not
  available or permitted. Task-state files are now explicitly described as
  continuity notes that must be read at task start, resume, or compaction
  boundaries when prior context may matter, then updated at checkpoints. The
  shared hook registration template now consistently resolves scripts through
  `${CODEX_HOME:-$HOME/.codex}`, and the skill READMEs plus `SKILL.md`
  contracts now state the same installer-versus-runtime split.
- Clarified that `multi_agent`, configured `[agents.*]` roles, hooks, and skill
  activation make subagent delegation possible but do not directly spawn
  helpers. Current runtime probes can ask Codex to use or spawn subagents, use
  delegation, or run parallel agents, or rely on a user-enabled local hook
  policy that injects a bounded read-only delegation request; the `codex exec`
  examples now use the current `--sandbox read-only` flag instead of the
  obsolete `--ask-for-approval` option.
- Added opt-in hook-assisted read-only subagent delegation for
  `global-context-management`: the `UserPromptSubmit` hook can now discover
  configured read-only agents from `$CODEX_HOME/config.toml` and
  `$CODEX_HOME/agents` when a local `$CODEX_HOME/hooks/global_context_policy.json`
  policy enables it, while keeping public templates free of personal paths.
- Clarified `global-context-management` and `config-codex` delegation guidance
  so a prompt request and a user-enabled local hook policy request are both
  treated as valid subagent authorization sources, while hooks still only
  inject model-visible context and do not directly call subagent tools.
- Clarified the read-only subagent lifecycle: the parent agent should ask
  helpers for concise final summaries, wait for results, consolidate them, and
  close spawned subagent handles when close controls are available once they
  are completed or no longer needed. When multiple helpers are running, the
  parent should close each completed handle as its terminal result arrives,
  continue waiting on the remaining handles, and report any unavailable or
  failed cleanup before finalizing.
- Documented the parent/subagent mental model in the `config-codex` and
  `global-context-management` READMEs.
- Clarified that direct live hook probes with synthetic `session_id` values can
  leave scaffold-only task-state directories, and removed the no-`session_id`
  manual fallback path from the task-state hook contract.
- Extended `global-context-management` local template validation to prove an
  existing nonempty `current.md` task-state file is preserved for the agent to
  read instead of being overwritten or injected into hook context, and tightened
  hook templates so reused task-state files are chmod-repaired to `0600`.
- Changed task-state hook behavior to advertise-only: `SessionStart` injects
  the session-scoped path without creating a missing `current.md`, while
  `UserPromptSubmit` only advertises or reuses the same path for complex
  prompts and does not create task-state, SDLC run state, or workflow state.
- Tightened the `global-context-management` `SKILL.md` non-goals so a missing
  global task-state path no longer permits repo-local or manual fallback state;
  repo-local task-state files remain explicit-user-request only.
- Aligned the `config-codex` AGENTS template and skills README with the global
  script-execution policy: read-only inspection or validation scripts may run
  when they do not modify files, services, external systems, credentials, or
  persistent state, while mutating scripts still require explicit Run/Execute
  wording.
- Updated the `global-context-management` hook template so hook commands
  resolve scripts through `${CODEX_HOME:-$HOME/.codex}` and work with
  non-default local Codex homes.
- Tightened the `config-codex` skill contract so existing user `AGENTS.md` and
  `config.toml` files are patched in place rather than replaced, with
  conflicts reported instead of silently overwritten.
- Tightened the `helmchart` Codex skill with more accurate `appVersion`
  guidance, dependency-aware strict validation, safer securityContext and RBAC
  mutation rules, trigger-scope metadata, a reusable chart validation helper,
  and lightweight trigger eval prompts.
- Clarified the `align` Codex skill guidance and metadata so alignment passes
  operate as cautious senior code-review style sweeps: audit-first,
  evidence-driven, wiring-aware, conservative around public contracts and
  business logic, and still focused on fixing verified low-risk gaps across
  code, tests, docs, workflows, CLI/help output, config, and applicable project
  skills.
- Updated the `create-pr` guidance and metadata so Codex treats explicit
  user-supplied PR titles and bodies as authoritative instead of inferring a
  generic title from the branch name.
- Tightened the `create-pr` current-feature-branch path so invoking it from a
  non-default branch reuses that branch, stages existing work with
  `git add -A`, validates the staged diff, commits before switching or
  merging, pushes the branch, and opens or reuses the PR without creating
  another branch.
- Updated the `create-pr` guidance and metadata so PR commits always stage
  current dirty work from the repository root with `git add -A` instead of
  narrowing commits to selected paths.
- Expanded `create-pr` so Codex can prepare one or more conflict-free PR
  branches against the default branch, use the current branch as the target
  when no branch is provided, check ordered multi-branch merge paths, preserve
  one PR per branch, and report the manual merge order.
- Tightened `create-pr` so known branch-owned validation, build, lint, test,
  or GitHub check failures are repaired when safe before the PR link is
  presented as the completed outcome.
- Expanded `review-pr` so Codex can review PRs by number, URL, or current
  branch, distinguish user-owned, same-repository, forked, writable, and
  externally owned branches, resolve safe base-branch conflicts only when
  permissions allow, and report exact blockers when a contributor branch cannot
  be updated.
- Updated `install-skills.sh` so source-owned renamed or removed skills
  converge on reinstall and target-only skills are listed at the end with a
  short default-target `--remove-skill` hint instead of being silently ignored.
  The installer help and README now state the no-argument install and default
  removal targets, plus the custom-destination removal form.
- Aligned the reusable skill set with current skill and workflow conventions:
  `align-skill`, `attach-ubuntu`, and `nebius` now state the repository
  script-execution policy explicitly, while `github-workflows`,
  `publish-image`, and `python-project` templates use current action major
  pins verified from upstream action repositories, and skill reference docs pass
  focused Markdown lint checks.
- Refined `create-pr` and `review-pr` to follow stronger Git and GitHub PR
  best practices: `create-pr` refreshes base-branch context, avoids opening
  PRs from a dirty tree alone, and prefers draft PRs for incomplete work, while
  `review-pr` distinguishes safe local rebases from shared-branch cases that
  should use non-destructive updates, preserves unresolved reviewer concerns as
  explicit blockers, and routes selectively to sibling skills.
- Expanded `skills/README.md` with explicit Codex chat prompt examples,
  including copy-pastable `create-pr` and `review-pr` usage plus the GitHub
  prerequisites those skills expect before they can act.
- Updated the shared `python-project` skill to explain when a minimal
  compatibility `setup.py` shim still makes sense alongside `pyproject.toml`.
- Updated `create-pr` so local-work PR creation explicitly stages the complete
  monorepo diff with `git add -A` before committing, and stops instead of
  path-limiting the commit when repo-wide staging would include work that
  should not be part of the PR.
