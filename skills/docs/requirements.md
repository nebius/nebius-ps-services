<!-- markdownlint-disable MD001 MD024 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
# Project Requirements

<!-- REQUIREMENT: REQ-001 status=active priority=P0 type=feature -->
### REQ-001: Publish portable, discoverable engineering skills

#### User Story

Codex and Claude Code users and repository maintainers need each workflow to remain a public,
reusable skill with deterministic discovery, bounded instructions, and
reviewable supporting assets.

#### Acceptance Criteria

- AC-001: Every installable skill is rooted at a directory containing
  `SKILL.md`, with optional scripts, references, assets, evaluations, and agent
  metadata kept within that skill boundary.
- AC-002: Native plugin managers place skills in their selected host installation.
  REQ-104 owns migration from copied discovery roots and installer retirement.
- AC-003: Skill instructions, examples, and generated public artifacts contain
  no secrets, private endpoints, customer data, or environment-specific
  credentials.
- AC-004: Local single-skill and parent-catalog installations of the same
  authenticated repository and skill scope recognize one another as the same
  skill source. Registered repair worktrees additionally require an exact
  reviewed revision and owner binding.
  Ownership converges to the selected source without changing unrelated skills.
- AC-005: Identical shared hook payloads produce one installed file and one
  registration per event without a duplicate-destination notice. Conflicting
  payloads fail preflight before skill or hook writes.
- AC-006: Shared hook runtime dependencies are included in expected-file
  reporting and changed/unchanged totals. A runtime-only update triggers the
  same restart notice as any other changed hook payload.

#### Negative Criteria

- NC-001: Runtime hooks must not require a duplicate user-skill installation
  under `${CODEX_HOME}/skills`.
- NC-002: Installation must not overwrite unmanaged or differently owned skill
  directories.

#### Validation Method

Validate the source catalog, installer defaults, skill metadata, and installed
layout against repository checks and current official Codex and Claude
skill-location guidance.

#### Test Method

Run the installer and skill contract tests with disposable destination roots,
including idempotency and ownership-conflict cases.

#### Evaluation Method

Review source-to-install parity and confirm fresh Codex and Claude runtimes
discover installed skills from their selected roots; missing runtime evidence
remains explicit.

<!-- /REQUIREMENT: REQ-001 -->

<!-- REQUIREMENT: REQ-002 status=superseded priority=P0 type=constraint -->
### REQ-002: Enforce one fail-closed project contract lifecycle

#### User Story

Project contributors need canonical requirements and design to be established,
validated, and reconciled before implementation can be represented as complete.

#### Acceptance Criteria

- AC-001: Managed projects use `docs/requirements.md` and `docs/design.md` as
  the canonical requirement and design pair, with stable record identifiers and
  one owner-issued receipt.
- AC-002: Lifecycle state progresses through planning, implementation,
  reconciliation, project-instruction verification, and sealing without hooks
  semantically authoring specifications.
- AC-003: Exact project scope, receipt digests, write epochs, conditional
  project rules, and reload requirements fail closed on stale or ambiguous
  evidence.
- AC-004: Successful material project writes are recorded without routine
  per-write reconciliation context, and one terminal Stop request directs the
  agent to review the accumulated selected-project implementation delta.
- AC-005: Final reconciliation updates requirements only for accepted intent
  changes and design only for implemented boundary or evidence changes;
  implementation-only or reverted changes may preserve both documents
  byte-for-byte after explicit validation at the latest write epoch.
- AC-006: Lifecycle prompts and completion reports distinguish the required
  project-instructions decision from repository file creation: `not-needed` is
  a verified successful outcome and leaves a missing project `AGENTS.md`
  absent.
- AC-007: A clear statement that existing users depend on a project and future
  code or interface changes must not break them is explicit compatibility
  intent even when it does not use `GA`, `backward compatibility`, or another
  prescribed keyword. The semantic owner captures that intent in the canonical
  specs before implementation and makes it available to the current turn.
- AC-008: Explicit project compatibility intent protects supported observable
  behavior and public interfaces, including APIs and public import paths, CLI
  commands, flags, output and exit behavior, configuration schemas and
  defaults, persisted formats, and upgrade paths. Breaking one of those
  surfaces requires explicit approval, a deprecation or migration plan, and
  regression coverage; private internals retain one canonical path.
- AC-009: Conditional project-instruction discovery keeps the exact selected
  project as the rule target while resolving the nearest matching configured
  project-root marker from that directory through the enclosing Git root as
  the instruction-chain root. An empty marker list retains selected-directory
  discovery semantics.
- AC-010: The first Stop continuation from `implementation-open` atomically
  enters `reconciliation-required` before requesting reconciliation, preserves
  the implementation write epoch, and invalidates stale planning evidence. The
  transition must not depend on a Stop-generated continuation emitting a new
  `UserPromptSubmit` event.
- AC-011: Project-instruction rendering rejects a disposition that cannot be
  applied to the inspected target before publishing render evidence. A revised
  current-session decision may replace prior rendered rules only while holding
  the private-bundle render lock and when the canonical predecessor state
  exactly owns the current private rules bytes. The final replacement boundary
  revalidates the identity and exact bytes of both predecessor state and rules;
  replacement is atomic and matching state is published next. Only a proven
  private I/O failure while publishing that matching state returns
  `RENDER_STATE_PUBLICATION_INCOMPLETE` and is safely recoverable by rerunning
  the exact decision. If replacement completed before its directory sync
  failed, that equal-bytes retry must re-sync the private parent directory;
  generic `UNSAFE_TARGET` remains terminal.
- AC-012: A new lifecycle session may continue automation ownership of an
  intact managed project `AGENTS.md` without new user approval only from a
  valid active workspace-private ownership entry that binds the exact project,
  target path, current whole-target digest, verified final-state digest, and
  active ownership receipt. When no entry exists, sealed session history may
  bootstrap one only if every relevant valid event agrees on that exact active
  authority and no retirement, incompatible generation, unsafe evidence, or
  ambiguity exists. An exact completed apply interrupted before registry
  publication records a pending generation bound to its receipt and state
  digest so only that writer can recover it. Otherwise, the first bootstrap
  records either active authority or a durable blocked subject state; removing
  conflicting evidence cannot trigger a later rescan, and only exact-digest
  adoption may supersede the block. The
  current session imports the verified receipt into its own private bundle
  before apply; unproven managed regions remain exact-digest adoption-gated.
- AC-013: `SessionStart` reports only the exact current session's lifecycle
  state. Historical session quantity, sibling project scopes, structural
  private directories, retention scans, and maintenance failures must not
  produce a project-contract audit failure, request specification work, or
  gate current implementation. Private maintenance uses no session-count
  retention threshold and creates no archive. It removes valid `sealed` and
  `waived` bundles after 30 inactive days, and valid `planning-required`,
  `planned`, `implementation-open`, and `reconciliation-required` bundles
  after 90 inactive days. The current session, `seal-armed`, unsafe, malformed,
  unknown, pending-publication, and legacy-required ownership evidence remain
  protected.
- AC-014: Private maintenance treats 1 GiB of allocated
  `${CODEX_HOME}/project-specs` storage as the high watermark only after every
  current workspace has a complete aggregate entry. A private root cursor
  rotates one bounded maintenance slice across inactive workspaces so age and
  pressure cleanup do not depend on reopening an old project. It reclaims the oldest
  ownership-safe terminal bundles in each complete workspace pressure slice
  toward 768 MiB before considering 90-day-expired unfinished bundles. Stable
  workspace and session locks,
  ownership-registry synchronization, explicit activity metadata, an fsynced
  identity-, registry-generation-, and canonical-registry-digest-bound cleanup
  journal, same-device atomic staging, and directory-relative
  no-follow deletion prevent a writer, crash, link, mount, or stale ownership
  snapshot from losing authoritative evidence. Bounded scan continuation and
  journal rotation prevent malformed prefixes from starving later recovery.
  Exact-schema aggregate private maintenance health cannot authorize pressure
  from partial or malformed state and remains diagnostic without routine
  user-facing context.

#### Negative Criteria

- NC-001: A missing coordinator, stale receipt, or incomplete spec pair must not
  be bypassed through hand-written lifecycle state or an independently
  authoritative receipt.
- NC-002: Project `AGENTS.md` must not be mutated before final reconciliation
  and the terminal seal transition.
- NC-003: Suppressing routine hook context must not remove post-success write
  accounting, hide recording failures, or permit sealing against a stale
  implementation epoch.
- NC-004: A hook must not imply that reconciliation always creates or changes
  project `AGENTS.md`.
- NC-005: Personal global compatibility defaults must not be copied into
  portable project instructions or suppress an explicit project compatibility
  rule; an active same-directory project instruction may satisfy the rule only
  when it already expresses the required contract.
- NC-006: Hooks must not infer compatibility semantics, and nested selected
  projects must not be forced to contain a duplicate local root marker when an
  effective marker exists at an ancestor within the enclosing Git worktree.
- NC-007: A continuation must not ask the agent to reconcile canonical specs
  while retaining a lifecycle phase that denies those exact spec mutations.
- NC-008: A missing, malformed, ownership-mismatched, unsafe, or concurrently
  changing render-state predecessor must not authorize replacement of existing
  private rules, and a managed target must not treat `existing-sufficient` as a
  renderable outcome. A predecessor-state change after validation but before
  final rules replacement must block without changing the rules.
- NC-009: Codex instruction discovery or marker presence alone must not confer
  mutation ownership. Unsealed, unverifiable, stale, retired,
  subject-mismatched, target-mismatched, unsafe, or ambiguous prior evidence
  must not be carried into the current lifecycle session. Retirement must be a
  durable tombstone: damaged or competing history cannot make an older active
  receipt authoritative again. Session IDs, timestamps, directory order, or
  filesystem metadata must not be treated as a causal ownership sequence.
- NC-010: Workspace ownership publication must be serialized, exact-schema,
  owner-only, single-link, bounded, atomically durable, and monotonic. A missing
  registry root must appear atomically with its valid generation-zero registry.
  A missing entry may bootstrap from unanimous sealed history once. A scan that
  finds one exact completed apply awaiting publication must bind a pending
  generation to that receipt and source-state digest; other sessions cannot
  import it, while the exact writer may advance it to active. A failed or empty
  scan must publish a blocked subject state before returning. An
  initialized but missing, unsafe, or malformed registry must never fall back
  to weaker historical selection. The same lock must cover authority preflight,
  target mutation, final state, conditional registry publication, and
  recovery-evidence release so a stale writer cannot follow retirement with a
  new active entry.
- NC-011: Raising a historical session-count cap, deleting an arbitrary oldest
  set, moving records into an archive, or silently discarding ownership or
  `seal-armed` evidence must not be used as lifecycle recovery or storage
  maintenance.
- NC-012: A cleanup decision based on an unlocked registry snapshot, a lock
  stored inside the movable session bundle, filesystem-following recursive
  deletion, a device-crossing tree, an unsafe activity record, or an
  unjournaled staging rename must protect the candidate and leave current
  lifecycle work available.
- NC-013: A partial root aggregate, malformed maintenance status, sealed
  lifecycle missing its bound final project-instructions state, changed
  same-generation registry, or malformed journal prefix must not authorize or
  indefinitely starve deletion.

#### Validation Method

Run owner validation, lifecycle transition tests, hook contract tests, and
project-instruction discovery/render/revision/apply/verify tests.

#### Test Method

Exercise every lifecycle phase, rejected transition, stale-evidence path,
missing-spec path, bounded waiver, repeated successful writes, terminal
reconciliation, unchanged-spec seal, and missing-target `not-needed` outcome
using disposable repositories and private state roots. Cover paraphrased
user-dependence intent, global-policy isolation, missing and human-owned
targets, same-directory overrides, nearest-ancestor root discovery, and empty
root-marker configuration. Exercise an `implementation-open` Stop followed by
canonical spec reconciliation without an intervening `UserPromptSubmit`. Revise
an owned empty render to needed rules in the same current-session bundle, and
prove that unowned or tampered predecessor bytes remain unchanged and blocked.
Mutate the predecessor state between validation and final replacement and
require the rules to remain byte-identical. Inject a matching-state publication
I/O failure through the CLI, require the distinct retryable result, then prove
that the exact rerun completes and re-syncs the parent directory after an
interrupted post-replacement sync while generic unsafe targets remain terminal.
Create a second lifecycle session after a sealed managed outcome and prove that
exact verified ownership continues without an adoption prompt or repository
write. Tamper each lifecycle, final-state, ownership, subject, target, digest,
mode, and link binding independently and require the original explicit
adoption gate to remain in force. Exercise more than 128 terminal,
unfinished, sibling-scope, structural, and unknown workspace entries without a
startup failure. Cover 30-day terminal retention, 90-day unfinished expiry,
1-GiB/768-MiB pressure hysteresis, exact-current and `seal-armed` protection,
ownership bootstrap and pending-publication protection, stable-lock races,
  crash-journal recovery, canonical registry digest drift, unsafe links and
  device crossings, malformed-status pressure, partial aggregate pressure,
  rotating journal continuation, idempotent bounded scan continuation, and
  reopening an expired session through a fresh lifecycle.

#### Evaluation Method

Confirm repeated implementation writes remain silent while advancing the write
epoch, one terminal reconciliation classifies the final delta, an explicit
project-instructions outcome is reported without promising file creation, and
the selected project reaches `sealed` with a current receipt or an explicit
bounded waiver. Confirm that explicit no-break intent is injected for the
current implementation and persists at terminal seal when project rules are
needed, without requiring magic words or weakening higher-level safeguards.
Confirm a Stop-generated continuation can immediately reconcile canonical
specs and that the transition neither advances the write epoch nor preserves
stale receipt, spec, rules, or planned-epoch bindings. Confirm an inapplicable
decision fails before render publication and that an exactly owned decision
revision reaches planning without deleting or bypassing private evidence.
Confirm the final replacement rejects either predecessor changing after
validation, and only `RENDER_STATE_PUBLICATION_INCOMPLETE` authorizes an exact
render retry that completes state durability while `UNSAFE_TARGET` still stops.
Confirm that the same active managed project instructions remain authoritative
through ordinary Codex discovery and that lifecycle ownership continuity uses
only sealed private proof, never global or ancestor instruction presence.
Exercise active bootstrap, conflicting generations, retirement tombstones,
unsafe or malformed history, initialized-but-missing registry state, a regular
workspace file, competing first-use root initialization, conflict removal after
a blocked bootstrap, created-publication failure followed by another session's
inspection and the original writer's recovery, retirement-versus-active writer
concurrency, publication failure and recovery, and a subsequent exact
active/retired lookup without session-ID ordering. Confirm routine maintenance
stays out of hook context, while bounded aggregate private status distinguishes
completed scans, protected pressure, lock contention, and retryable cleanup
errors. Treat source tests, disposable installation parity, restart/trust, and
fresh-session behavior as separate evidence gates.

<!-- /REQUIREMENT: REQ-002 -->

<!-- REQUIREMENT: REQ-003 status=active priority=P0 type=constraint -->
### REQ-003: Trust only canonical explicit spec and instruction helpers

#### User Story

Users who explicitly inspect, validate, migrate, recover, or mutate project
contracts need reviewed helpers with exact ownership and path checks, without
making those helpers an authority over ordinary agent work.

#### Acceptance Criteria

- AC-001: `maintain-project-specs` exposes one canonical helper for advisory
  `inspect` and `validate` plus explicit `migrate` and `recover`; lifecycle
  transition actions and alternate Python APIs are absent.
- AC-002: `project-agent-instructions` remains the sole explicit mutation
  helper for project instructions and continues to bind exact paths, evidence,
  ownership, digests, locks, and recovery state within that separately invoked
  workflow.
- AC-003: Source and disposable-installed tests bind the exact reviewed helper
  paths without trusting arbitrary repository scripts, basename lookalikes,
  symlinks, caller-authored receipts, writable package ancestry, or a helper
  source set whose identity or digest changes during execution. The classifier
  executes from an owner-only temporary tree containing only those snapshotted
  sources, so unsnapshotted sibling modules cannot enter import resolution.
- AC-004: Advisory hooks may locate a canonical read-only ownership classifier
  for bounded private retention, but they never execute lifecycle transitions,
  admit project mutations, or make helper availability a workflow prerequisite.

#### Negative Criteria

- NC-001: An arbitrary script with a matching basename or subcommand must not
  be treated as a trusted spec, instruction, or retention helper.
- NC-002: An advisory hook must not derive mutation authority from its copied
  hook location, an installed skill path, lifecycle state, or private evidence.
- NC-003: Public workflow guidance must not advertise retired lifecycle
  transitions, a no-op compatibility alias, or an automatic
  project-instruction mutation route.

#### Validation Method

Compare source and disposable-installed helper behavior, statically verify the
retired lifecycle API is unreachable, and prove hook helper discovery is
read-only, fail-safe, and irrelevant to ordinary workflow progression.

#### Test Method

Add regression tests covering the canonical public helper surface, missing or
spoofed retention helpers, writable or replaced classifier package trees,
partial registry proof, explicit instruction mutation ownership, absence of
transition imports, and source/disposable-installed parity.

#### Evaluation Method

Reproduce the former `planning-required` deadlock and show that ordinary work
continues without any lifecycle coordinator while explicit helper failures stay
contained within the requested helper operation.

<!-- /REQUIREMENT: REQ-003 -->

<!-- REQUIREMENT: REQ-004 status=superseded priority=P0 type=constraint -->
### REQ-004: Restrict project lifecycle authority to project-owned state

#### User Story

Codex users need a selected-project lifecycle guard to protect only the project
contract it owns, without turning that hook into a laptop-wide write policy.

#### Acceptance Criteria

- AC-001: The project-contract guard protects selected-project mutations and
  the authoritative `${CODEX_HOME}/project-specs` state owned by its receipt,
  decision, render, ownership, and lifecycle coordinators.
- AC-002: Fixed, provable writes outside the selected project and outside that
  lifecycle-owned private root pass through this hook, including Codex config,
  hook, task-state, installed-skill, and other user-file targets.
- AC-003: External pass-through does not grant authority, bypass another hook,
  or change lifecycle phase, write epoch, or selected-project mutation scope;
  the operating system, Codex permissions, destructive-action safeguards, and
  owning domain policies still decide whether the operation proceeds.

#### Negative Criteria

- NC-001: External pass-through must not permit lifecycle receipt or state
  forgery, mixed selected-project and external mutation, dynamic target
  evasion, symlink escape, or hard-link aliasing into protected state.
- NC-002: The project lifecycle hook must not deny an otherwise authorized
  external write merely because the target is under `${CODEX_HOME}` or is
  configuration, hook, task-state, installed-skill, or coordinator material.

#### Validation Method

Validate selected-project containment, lifecycle-private containment, resolved
external targets, and unchanged lifecycle state before and after pass-through.

#### Test Method

Cover config, hooks, task state, installed skills, unrelated user files,
selected-project targets, lifecycle-owned private state, mixed targets, dynamic
targets, symlink escapes, hard links, and every non-terminal lifecycle phase.

#### Evaluation Method

Confirm authorized external writes are no longer denied by this hook while
selected-project sequencing and authoritative lifecycle state remain protected.

<!-- /REQUIREMENT: REQ-004 -->

<!-- REQUIREMENT: REQ-005 status=active priority=P1 type=constraint -->
### REQ-005: Separate source, installation, and runtime activation proof

#### User Story

Maintainers need accurate evidence about whether a hook or skill repair exists
in source, is installed locally, and is active in a fresh Codex runtime.

#### Acceptance Criteria

- AC-001: Source tests, installed byte parity, hook registration and trust, and
  fresh-session behavior are reported as separate verification gates.
- AC-002: Hook installation preserves recoverable backups and reports when a
  restart and `/hooks` review are required.
- AC-003: Temporary recovery artifacts are removed only after the repaired
  runtime has independently demonstrated the intended fresh-session behavior.

#### Negative Criteria

- NC-001: Passing source tests or byte equality alone must not be reported as
  fresh-runtime activation.
- NC-002: A healthy final filesystem state after manual intervention must not be
  treated as proof that the original product-owned transition succeeded.

#### Validation Method

Record each source, install, registration, restart, trust, and fresh-session
gate independently.

#### Test Method

Run focused source tests, installer idempotency and parity checks, hook syntax
checks, and a clean post-restart advisory project-spec probe in the selected
project.

#### Evaluation Method

Classify completion only from the strongest completed gate and report any
remaining restart or fresh-session requirement explicitly.

<!-- /REQUIREMENT: REQ-005 -->

<!-- REQUIREMENT: REQ-006 status=superseded priority=P0 type=constraint -->
### REQ-006: Keep lifecycle enforcement proportional to material effects

#### User Story

Codex agents need to inspect, diagnose, test, and maintain workflow-private
inputs without a project lifecycle hook turning into a general command
allowlist or filesystem sandbox.

#### Acceptance Criteria

- AC-001: Ordinary read-only shell commands, pipelines, repository inspection,
  and reviewed read-only connector operations remain available in every
  lifecycle phase unless their declared operation has a material side effect.
- AC-002: The guard classifies and constrains known project mutations by their
  actual targets while leaving non-project security, permissions, and sandbox
  enforcement to their owning layers.
- AC-003: The exact current-session runtime declaration and semantic
  project-instruction decision may be authored in the caller-owned private
  workflow directory, while receipts, lifecycle state, render state, ownership
  state, and final state remain coordinator-owned.
- AC-004: Read-only activity and admitted private authoring do not advance the
  project write epoch or satisfy any lifecycle transition.
- AC-005: The lifecycle owner can atomically persist a mode-0600 validation
  receipt at the exact current-session private path without shell redirection,
  and current-turn lifecycle transitions can use a hook-issued opaque turn
  token.
- AC-006: First-time canonical specs can be marked intent-to-add through one
  exact selected-project Git transition, and caller-authored runtime or
  decision inputs can be normalized to mode 0600 through one exact
  current-session permission transition.
- AC-007: A command with fixed, provable effects wholly outside the selected
  project passes through the project-contract hook and does not advance its
  lifecycle write epoch, while remaining subject to the operating system,
  Codex permissions, destructive-action safeguards, and other domain hooks.
- AC-008: The reviewed Atlassian Rovo identity, access-discovery, fetch, search,
  Confluence read, Jira read, and account-lookup operations are classified from
  their exact canonical hook names and remain phase- and epoch-neutral across
  successful and failed connector responses. Connector-owned authentication or
  default-browser redirects remain governed by connector and workspace policy.

#### Negative Criteria

- NC-001: The lifecycle hook must not deny an otherwise authorized command
  solely because its executable is user-owned, absent from a fixed allowlist,
  or combined with other read-only commands.
- NC-002: Flexibility must not permit direct edits to canonical receipts,
  lifecycle state, generated project instructions, or project implementation
  before the required phase.
- NC-003: A stale session, incorrect turn token, symlinked coordinator, or
  receipt target outside the canonical private root must remain denied.
- NC-004: Bootstrap admission must not permit content staging, arbitrary Git
  index mutation, broader chmod modes or targets, cross-session permission
  changes, or edits to coordinator-owned private state.
- NC-005: Out-of-project pass-through must not admit direct lifecycle-state
  forgery, mixed selected-project and external mutation, dynamic or ambiguous
  targets, or any command that another security or domain policy denies.
- NC-006: Case or version drift in reserved provider families, method-name
  fragments, browser or computer-control families, arbitrary JavaScript, and
  unreviewed, renamed, malformed, or newly introduced connector methods must
  not inherit lifecycle-neutral treatment from the generic MCP read grammar.

#### Validation Method

Exercise the hook against representative read-only, known-mutating, private
workflow, cross-session, and ambiguous-target operations in every lifecycle
phase.

#### Test Method

Cover `cat`, `find`, `grep`, `nl`, read-only pipelines, quoted metacharacter
patterns, ordinary Git reads, exact canonical intent-to-add, the exact reviewed
Atlassian Rovo read set, generic read-only MCP calls, connector-owned
authentication redirects, mutating or unknown MCP methods, browser-control and
arbitrary-code tools, mutating Git and shell commands, exact private decision
inputs and mode normalization, mixed targets, and symlink escapes. Exercise
fixed external targets and working directories separately from mixed or
ambiguous project-affecting commands.

#### Evaluation Method

Replay the originally blocked canonical connector names in disposable lifecycle
fixtures, then confirm that implementation writes still require a validated
plan and open transition. Keep installed and live connector proof separate.

<!-- /REQUIREMENT: REQ-006 -->

<!-- REQUIREMENT: REQ-007 status=active priority=P0 type=constraint -->
### REQ-007: Repair repo-owned skill and guard defects without evasion

#### User Story

Users of either supported agent need confirmed repository-owned skill, hook
or helper defects repaired at their canonical source so authorized work can
continue, including small tasks and non-blocking failures. Configuration
workflows must distinguish defective repo-owned guards from legitimate external
policy denials before attempting repair.

#### Acceptance Criteria

- AC-001: A blocked config operation identifies the denying hook, its active
  registration, canonical source owner, installed provenance, and documented
  ownership boundary before proposing repair.
- AC-002: When the current request authorizes the repo-owned repair, the
  workflow reproduces the false denial in a focused test, changes canonical
  source first, validates it, synchronizes through the documented installer,
  reports restart/trust boundaries, and retries the identical authorized edit.
- AC-003: When the denial is owned by the operating system, sandbox,
  enterprise policy, an external or unknown-provenance guard, or a source
  outside current authority, the workflow reports the exact blocker and the
  smallest out-of-band action instead of attempting evasion.

- AC-004: A confirmed repository-owned skill, hook or supporting-helper defect
  encountered during an authorized task triggers source-first repair, including
  small tasks and non-blocking defects. Reproduce the defect, narrowly repair
  canonical source, review and validate it, install through the repository's
  existing script, verify the repaired path and continue the original task
  without repeating approval for the in-scope repair and installation.
- AC-005: Compact native global guidance routes both supported hosts to the
  shared global-context-management procedure. Setup owners patch only the
  selected native instruction surface and detect missing or stale policy.
  No additional repair hook, background loop or retry-budget owner is created.
- AC-006: Preserve active mode, explicit read-only scope, invocation restrictions,
  permissions, workflow ownership, checkpoints, repair budgets and deadlines.
  Reconcile uncertain effects before retry; distinguish source checks, installed
  parity, hook registration/trust and observed resumed execution. A reload or
  external trust requirement remains explicit; no installed-only repair,
  guard weakening, blanket catalog refresh or unrelated cleanup is implied.

- AC-007: Treat a required workflow gap as a defect only when an existing
  authorized outcome or invariant requires the missing step. Optional
  optimization and new capabilities remain proposals. Pause at a safe owned
  checkpoint, preserve the original acceptance and authority ceiling, and
  recheck current permissions before installation and replay.
- AC-008: Bind continuation to the repaired revision and compatible checkpoint.
  Coordinate affected consumers before in-place shared-runtime updates. Restore
  only task-owned candidate bytes when unchanged; concurrent drift prevents
  automatic rollback. Never reset budgets or erase failed evidence.
- AC-009: Independently qualify Codex and Claude with disposable executable
  repair trials. Observe initial failure, canonical correction, supported
  installation, activation and successful original output separately. Keep
  fixture answers outside the scored agent and preserve inputs and siblings.
  Static wording and explanatory answers do not prove repair-and-resume.

- AC-010: When accepted user authority already includes necessary workflow
  support repairs and local commits, the bound automatic-workflow coordinator
  can seal a reviewed repair in its original source catalog between executions.
  Bind the accepted authority reference, local installed provenance, exact
  source branch/head, complete changed-file hashes/modes and validation/review
  evidence. Reject unrelated/product changes, foreign or fenced ownership,
  frozen executions and active leases/claims. Recover only the journaled exact
  clean direct child without advancing product state, resetting budgets,
  fabricating root-turn receipts or reusing closed grants.

- AC-011: A proven workflow-helper validation defect may resume a stopped,
  blocked task through an explicit Worktree-owned helper revision. Require
  current coordinator authority, the counted classifier dispatch, exact old
  immutable basis/assignment/blocked receipt, independently observed native
  termination and released runtime/evaluator ownership. This transition does
  not fabricate steering, reinterpret a design/test defect or renew a budget.
  The selected task must be the only remaining unadmitted task in its wave.
  Other members must be finished and ordinarily admitted with exact immutable
  assignment, result, acceptance and termination evidence. Reject incomplete
  partitions, ready peers, other active or reserved tasks and uncertain ownership;
  never retire peers to satisfy this condition. Preserve admitted peer history.
- AC-012: Bind the reviewed canonical source and installed helper change to the
  original objective, specifications, locked plan, task definition, acceptance
  policy and retained candidate. Only the admitted helper closure may change.
  The selected catalog's existing `sdlc-implement-plan/SKILL.md` may be replaced
  within that exact review to keep worker recovery instructions consistent.
  Require valid before/after identities; adding or deleting this instruction,
  changing other skill instructions outside the existing helper owners, or
  changing product instructions remains forbidden. Diagnostic observation of
  this delta does not approve or adopt it.
  Preserve original assignment and failure bytes; append immutable revision and
  replacement-assignment evidence with one current owner pointer. A stale
  writer or partial, foreign, unreviewed or semantic-contract change fails
  before product effects. Exact crash replay produces no duplicate attempt.
- AC-013: Resume through the normal fresh-worker recovery owner and rerun all
  affected acceptance against the repaired helper and exact candidate. Old
  failure or acceptance evidence cannot certify the new revision. Historical
  receipts remain attributable to their original assignment and attempt.
  Already-admitted peers may enter normal integration only through an explicit
  immutable proof that includes each peer in every helper-only revision between
  its accepted basis and the current basis, with all non-helper inputs identical.
  Do not rewrite or replay those peers; normal aggregate validation remains
  mandatory. An unexplained basis mismatch still fails. No
  helper revision grants a product commit, integration, publication or broader
  authority; support-source commits retain their separate existing boundary.

- AC-014: When an admitted helper repair introduces a verified regression before
  its original oracle can be rerun, the classifier may record an unsuccessful
  qualification against the same counted issue. Bind the active dispatch,
  immutable helper review/revision, exact new blocked result, real termination,
  unchanged candidate and bounded regression evidence. Preserve the unresolved
  original oracle, every parent repair and invalidation; never claim the same
  original cause recurred, resume a parent or renew an allowance. A new diagnosis
  and counted attempt remain required before correcting and qualifying the remedy.
  Stopped diagnostic intake after a helper update may retain the old selected
  basis only with exact completed qualification, current stopped proof and
  unchanged non-helper inputs. Record and recheck observed helper drift without
  approving it; reviewed helper adoption remains required for worker recovery.

- AC-015: A typed suspended-issue recurrence may obtain current stopped-task
  diagnostic proof across an exactly reviewed helper-only update. Preserve the
  selected old assignment and basis, exact blocked receipt, termination, candidate,
  quiescence and non-helper inputs. Revalidate frozen proof at every admission;
  it grants no worker, adoption, acceptance or completion authority.

- AC-016: Typed stopped-worker diagnostic intake may admit a distinct validation
  issue across an exactly reviewed helper update without changing the selected
  basis, candidate or worker authority. When a missing owner prevents charging
  the support defect, preserve the old checkpoint and evidence, qualify source
  and installation, then count the defect through the repaired owner before
  worker or product effects. Never backdate accounting or claim installation
  occurred after the charge. Normal reviewed adoption and fresh native recovery
  remain required; source, installed, preflight and product proofs stay separate.

- AC-017: A counted, proven source-contract gap may revise accepted document
  inputs through one coordinator-owned prepare/seal transaction. Preserve the
  original input archive, manifest, objective provenance, textual authority,
  failed candidates and repair history. Bound exact source scope, canonical pair
  publication and installed helper closure; journal the Git commit and one
  input-only objective revision. Revalidate complete source obligations and the
  preserved program, then require fresh impact, planning and acceptance.
- AC-018: When an authorized revision supersedes an unfinished assignment, an
  explicit verification continuation may carry its pending environment repair
  to an actual replacement. Preserve the original counted dispatch, criteria,
  failure and parent chain; no old task is declared complete. Require fresh
  producer-owned acceptance and normal replacement completion before the repair
  owner accepts a typed replacement-verification proof. Unmapped obligations,
  original failed outcomes and downstream revalidation remain unresolved. A
  sealed source continuation preserves the complete invalidation union through
  every original ancestor and final revalidation; immutable classifications are
  never rewritten or used to drop newly required design gates.

- AC-019: A private design-draft formatting failure inside an unsealed source
  revision receives a truthful pending-revision classification and ordinary
  counted repair. Preserve the original prepare, basis, source files, failed
  drafts and all suspended obligations. Reviewed helper changes may be adopted
  only through immutable counted receipts; diagnostic observation grants no
  adoption or publication authority. Complete the draft-only child and restore
  the specification repair before ordinary source publication or sealing.

- AC-020: An authored, unsealed source revision may receive one counted,
  immutable scope amendment for a proven manifest/provenance dependency gap.
  Preserve the original preparation, semantic publication, failed validation,
  candidate and all repair obligations. Relocate only the new manifest into its
  existing extraction namespace; update only bounded declared existing maintained active/canonical digest
  fields in one admitted zero-identifier informative JSON source, deriving each
  value from the exact selected contract or canonical pair. Preserve every other metadata value and JSON type; reject
  source, oracle or policy changes. Reviewed helper adoption grants no product
  edits; restore the specification repair before authoring and full validation.

- AC-021: A steering-input failure after a sealed source revision and before
  replacement planning receives a truthful counted diagnostic route. Bind the
  immutable source seal, objective, pair, program, retained stopped candidates
  and released resources. Preserve the selected old plan and basis as history.
  Reviewed helper drift grants neither adoption nor worker authority; ordinary
  fresh planning owns the later basis. Preserve the original specification
  repair and all issue counts; do not fabricate a future wave or active worker.

#### Negative Criteria

- NC-001: Repair must not switch writers or directories to evade classification,
  use shell redirection to bypass controls, edit only an installed hook, disable
  or unregister the guard, or mutate the original target before owner repair.
  Fresh worker identity is allowed only through the explicit recovery owner.
- NC-002: A source repair must not weaken owner-private state protection,
  destructive-action safeguards, workflow-owned controls, or an external
  security policy. Project lifecycle observation remains advisory.

#### Validation Method

Trace the compact global trigger through the shared repair procedure and
source, installation, registration and active-runtime boundaries. Verify repairs
at their causal owner while preserving authority, workflow state and budgets.

#### Test Method

Test active native policy detection, small-task and non-blocking repair scope,
scoped installer ownership and idempotency, and read-only and denial boundaries.
Use disposable end-to-end skill-helper and false-block hook cases that fail
before source repair and complete the original operation after reviewed install.
For helper revisions, additionally cover unchanged semantic contracts and candidate,
immutable history, old/new helper closure, stale writers, partial installation,
foreign authority, wrong failure/dispatch, crash boundaries and fresh acceptance.

#### Evaluation Method

Observe source repair, supported installation and successful continuation of
the original operation as separate claims. Include a denied config patch that
retries unchanged, confirm owner-private state remains protected and the
project-spec observer remains neutral, and retain failed or unavailable trial
results without treating static checks as runtime proof.

<!-- /REQUIREMENT: REQ-007 -->

<!-- REQUIREMENT: REQ-008 status=active priority=P0 type=constraint -->
### REQ-008: End every troubleshoot invocation with a concise outcome report

#### User Story

Users invoking `$troubleshoot` need a clear answer about what was fixed, what
was verified, and who must do what next without a report-format problem
interrupting safe diagnostic or repair work.

#### Acceptance Criteria

- AC-001: Every explicit `$troubleshoot` turn establishes a turn-scoped report
  obligation even when no remediation-budget marker is created, but the
  obligation is advisory during an ordinary, non-exhausted Stop.
- AC-002: The normal user-visible report has exactly four required sections:
  `Outcome`, `Root Cause And Fix`, `Verification`, and `Next Action`. It states
  one supported classification, confidence, fixed scope, current state, root
  cause, changes made, verified and unverified scope, and an exact next-action
  owner, action, and done condition. A bounded `Evidence Appendix` is optional.
  Public HTTPS links may be used after private-host validation. Prefer local
  evidence labels as plain inline-code, repository-relative slash-separated
  paths with an optional positive line suffix. A local inline or Markdown
  target may instead be repository-relative, platform-native absolute,
  home-relative, or a constrained local `file:` URI when its decoded,
  canonical destination remains inside the Git repository root derived from
  the event working directory. Existing candidates resolve symlinks; a
  nonexistent candidate uses lexical containment beneath the deepest existing
  ancestor. When no Git root can be proven, absolute, home-relative, and local
  `file:` forms are unsafe because containment is indeterminate. Reject parent
  or symlink escape, ambiguous encoding or Markdown link syntax, renderer-active
  schemes, remote file authorities, credentials, query or fragment components,
  UNC paths, and non-native separators or path syntax. Repository containment
  validates only the reference address and never exempts the decoded target,
  link label, surrounding prose, file content, secrets, or private endpoints
  from independent safety checks.
- AC-003: `DIAGNOSED-FIXED` means the causal owner and earliest divergence are
  proven, an owner-correct repair is applied, and the original reproducer plus
  focused regression and source or boundary checks pass for the named fixed
  scope. Installation, deployment, restart, or live replay may remain
  explicitly unverified with a concise next action. `VERIFIED_FIXED` remains
  reserved for complete end-to-end proof, while `DIAGNOSED_NOT_FIXED` means the
  cause is diagnosed but no owner-correct repair was applied.
- AC-004: Ordinary malformed, incomplete, `FAIL`, or `UNKNOWN` report content
  records an advisory-incomplete disposition and allows Stop to continue. It
  must not request another turn, deny later tools, or substitute a generated
  fallback report. The workflow continues safe evidence collection and repair
  while a decision-changing bounded experiment remains.
- AC-005: Exact remediation-budget exhaustion remains a hard Stop contract and
  cannot use `DIAGNOSED-FIXED`. A contained local-reference format defect is
  advisory, while an ordinary report containing sensitive content, an
  outside-repository target, traversal or symlink escape, or an unsafe local
  URI closes its obligation and terminates with one bounded deterministic
  warning; it must not request a model-authored replacement. Stop is terminal
  detection and does not claim to retract output already rendered by the host.
  Generated exhausted-report fields must replace over-limit reference markup
  atomically rather than truncate through a Markdown or inline-code token.
  Invalid trusted coordination state, missing mutation authority, and
  independent peer Stop policy remain fail-closed.
- AC-006: The workflow documents that host or process termination before any
  Stop event cannot be converted into an assistant response by a local hook.
  A later resumed turn reports the interrupted state without claiming proof
  that the hook could not observe.
- AC-007: The shared Stop arbiter keeps a peer continuation or terminal result
  authoritative. It evaluates every registered troubleshooting, SDLC, and
  prompt-session delegate for workflow transitions and cleanup, retains the
  first terminal result in delegate order, and finalizes a valid concise report
  transactionally. Project lifecycle has no Stop delegate. If finalization
  fails after a peer terminal result, that first result remains authoritative
  and gains only a generic trusted-state warning. An ordinary
  advisory-incomplete report never becomes a competing Stop decision.
- AC-008: The report-obligation sidecar uses one current schema and canonical
  status machine. An older active schema is not migrated in place; it fails
  closed with an actionable fresh-session instruction, and activation must not
  proceed while an older active obligation remains. Activation preflight emits
  schema/status counts only, preserves recognized terminal history under the
  exact v1 and v2 schemas, and fails closed on active legacy, unknown-schema,
  unsupported-status, unreadable, or malformed sidecars.
- AC-009: A valid resolved remediation marker is completed evidence rather
  than an exhausted tool lock. A later bare `$troubleshoot` invocation keeps
  the saved profile and admits discovery without pending fresh-marker state.
  Explicit profile flags use the profile-only authorization handshake while
  preserving the resolved marker core. Post-exhaustion fresh-state handoff
  remains fail-closed and admits only one exact `apply_patch` targeting the
  advertised `current.md` until promotion: update when the file exists or add
  only when it is absent.

- AC-010: A blocked or unresolved handoff states whether execution is running,
  paused or stopped, the last observed worker state and time, the failed steps,
  expected versus actual behavior, and the exact safe error or an explicit
  unavailable/redacted detail. It supplies decision-relevant evidence references,
  what each proves and leaves unknown, attempts used/allowed from the owning
  ledger, diagnostic activity separately, and the actual stop reason. Unused
  attempts are a ceiling, not a requirement to repeat uninformative work.
- AC-011: Every operator request names who can act, what to inspect or answer,
  the incident selector/window, safe retrieval steps and an observable result
  that would change the next decision. Complete available authorized agent work
  first. If evidence is irretrievable, say so and distinguish a supported next
  route from a proposed policy change; never offer an unimplemented bypass,
  ask to paste secrets, imply a passing rerun explains an old failure, or reset
  the budget. SDLC coordinators use this handoff for incomplete final outcomes
  while preserving classifier, repair, delivery and authority ownership.

#### Negative Criteria

- NC-001: An ordinary report-format defect, unknown criterion, unavailable log
  source, or non-passing check must not stop the agent, deny tools, or consume a
  remediation attempt by itself.
- NC-002: Reporting must not loop, fabricate evidence, expose secrets, emit a
  large generated substitute report, create a second automatic report, or
  obscure a successful source repair behind `DIAGNOSED_NOT_FIXED` merely
  because activation remains pending.
- NC-003: A concise report must not hide material unavailable components,
  unverified activation or live state, missing log intervals, or another
  decision-relevant coverage gap; summarize them under `Not verified` and give
  the exact next action.
- NC-004: The hook validator must not be described as sanitization or complete
  secret detection, and a terminal warning must not echo rejected content.
- NC-005: Resolved evidence must not be relabeled as an exhausted terminal
  marker, force a fresh blocker before discovery, or admit an add operation for
  an existing task-state file, a delete or delete/add replacement, shell
  rewrite, or unrelated tool during an actual pending authorization.

#### Validation Method

Validate invocation tracking, concise field-specific parsing, advisory ordinary
Stop behavior, `DIAGNOSED-FIXED` semantics, safe reference validation,
sensitive-output terminal detection, strict exhaustion composition,
interruption handling, schema migration boundaries, bounded prompt context,
all-delegate Stop-arbiter behavior, resolved-session reuse, and exact pending
patch admission.

#### Test Method

Cover source-fixed/runtime-pending, verified, diagnosed-unrepaired, blocked,
tool-error, ordinary early-stop, malformed and partial reports, sensitive
content, local reference forms and full-Git-root containment, old-schema
resume, atomic state
failure including peer-terminal finalization, repeated Stop, budget exhaustion,
inclusive 5/120 limits, nested-working-directory and exhausted-fallback
containment, resumed
interruption, and composition with continuing and terminal SDLC and
prompt-session delegates while project-spec status remains absent or neutral.
Cover a bare invocation and an explicit profile change
from valid resolved state, plus actionable denial text for rejected pending
writers.

#### Evaluation Method

Invoke `$troubleshoot` with and without a remediation marker and confirm that
ordinary report quality is advisory, hard boundaries remain fail-closed, and a
successful source repair produces one concise `DIAGNOSED-FIXED` report with an
exact activation next action. In a disposable fresh session, force only fake
sensitive content and confirm the original may remain visible but no automatic
continuation or second assistant report is created.

<!-- /REQUIREMENT: REQ-008 -->

<!-- REQUIREMENT: REQ-009 status=superseded priority=P0 type=feature -->
### REQ-009: Capture and route bound-session prompt intent safely

#### User Story

Implement and Agentic SDLC users need every direct prompt to reach the
current agent normally. When the current Codex session is explicitly bound to
an active managed objective, eligible material intent should also be captured
in that objective's canonical prompt without turning capture into an execution
gate or requiring the user to locate and edit the prompt file.

#### Acceptance Criteria

- AC-001: An exact workspace initialization or workflow invocation binds that
  current Codex session and registers one active canonical objective for the
  selected workflow and project. A compatible active objective in the private
  registry must not implicitly bind another session. Session binding and
  prompt capture are subordinate metadata and must never be prerequisites for
  delivering or executing a direct prompt in the current agent turn.
- AC-002: `UserPromptSubmit` prompt intake is non-blocking for direct root-agent
  prompts. Recognized secrets, stale writer provenance, binding conflicts,
  ambiguous objectives, unsafe private state, capture failures, and unexpected
  intake errors skip or report capture without returning a stop decision.
- AC-003: Every eligible safe direct turn after an exact current-session
  binding receives durable session and turn provenance when metadata-only
  staging succeeds. Staging persists bounded identity, digest, workflow,
  project, token, and timing fields but never the submitted prompt body or a
  raw prompt journal.
- AC-004: The current agent classifies the already-delivered prompt as merge,
  no-op, or sensitive. Only objective intent, steering, constraints, material
  clarification answers, and acceptance changes may produce a project-intent
  projection. Skill, workflow, shell, tool, delivery, agent-control, status,
  conversation, unrelated, and duplicate-only turns do not mutate the prompt.
- AC-005: A mixed turn persists and merges only its durable project-intent
  projection. That projection is concise and lossless with respect to every
  selected fact, value, negation, decision, uncertainty, example, reference,
  constraint, and acceptance outcome while excluding ephemeral execution or
  conversation clauses. Commands remain eligible when they define a project
  interface, behavior, example, or verification contract rather than request
  immediate execution.
- AC-006: Accepted prompt updates use version-separated staged, accepted, and
  consumed event-v2 states, canonical prompt identity, compare-and-set writes,
  and an exact-once operation marker bound to both the operation identity and
  accepted projection digest. A capture conflict may leave bounded private
  diagnostic state but cannot stop the direct request, auto-rebase over prompt
  drift, or create a second workflow execution path.
- AC-007: A staged event may be newly classified only by its matching current
  Codex session and current-turn claim. An already-accepted immutable
  projection may complete its exact merge and consume transition, but an older
  staged event must never be classified from later conversation context.
- AC-008: Within an explicitly bound Implement session, the primary
  checkout project and manifest-proven managed-lane project resolve as one
  logical active objective for capture, registry updates, and prompt-result
  validation. The alias does not establish a fresh-session binding, and
  unrelated projects remain ineligible for capture.
- AC-009: Prompt workspaces use one canonical v3 schema with a collision-safe
  five-character user-facing prompt reference at the filename prefix and the
  existing full internal prompt ID as authority.
- AC-010: A one-time prompt-workspace v2-to-v3 migration preserves editable prompts, immutable
  run revisions, bindings, queues, active objectives, and manual edit support;
  users can resolve `run` targets by unique reference, full ID, or filename.
- AC-011: Prompt-session event-v1 records and their raw journals remain inert
  in their original namespace. Event-v2 does not read, migrate, rewrite, or
  delete them, and it has no legacy compatibility path.
- AC-012: Manual prompt-file edits never auto-run and remain effective only
  through an explicit Implement or SDLC `run` invocation.
- AC-013: Source implementation, hook installation, hook registration and
  trust, restart, and fresh-session behavior remain separately reported proof
  gates.

#### Negative Criteria

- NC-001: Unbound, ambiguous, Stop-generated continuation, subagent, no-op,
  sensitive, stale-session, failed-capture, or replayed turns must not update an
  objective, but prompt-intake policy must not prevent the direct user turn
  from running. A unique active Implement or SDLC objective must not
  make an otherwise unbound fresh session capture-eligible. An unbound direct
  turn emits no prompt-intake context or state even when its content matches
  the capture-specific secret detector.
- NC-002: Secrets or recognized credential material must not be persisted in a
  prompt body, project-intent projection, canonical prompt, diagnostic, or
  test artifact. A recognized pre-stage match creates no event; a later
  sensitive disposition retains no submitted digest, operation token, or
  projection.
- NC-003: A short prompt reference must never become canonical identity, and a
  collision must fail closed rather than select an arbitrary prompt.
- NC-004: The generic context hook must not become a workflow router, and a
  second independent Stop hook must not race the shared lifecycle arbiter.
  Prompt-session Stop evaluation must not block completion or request a
  continuation solely because capture is staged, accepted, incomplete, or
  internally invalid.
- NC-005: Prompt schema v3 must not retain parallel v2 write behavior,
  compatibility aliases, or a second canonical prompt path.

#### Validation Method

Validate unconditional hook pass-through, metadata-only event-v2 ownership,
current-session/current-turn authorization, file modes, atomic writes,
no-follow path handling, selective projection, secret non-persistence,
projection-bound operation identity, idempotency, prompt migration, ref
resolution, logical primary/lane identity, workflow adapters, non-blocking
shared Stop arbitration, explicit current-session binding, and
source/install/runtime separation.

#### Test Method

Use disposable Codex homes and repositories to cover wrapper-level pass-through
for every structured and unexpected intake failure, binding, dispositions,
the project-intent allowlist and no-op list, mixed prompts, commands as data,
contextual clarification answers, metadata-only stage/accept/consume/discard,
concurrent and duplicate turns, projection substitution, manual drift,
secrets, stale events, event-v1 isolation, explicitly bound primary/lane
aliases, fresh-session active-objective non-attachment, workflow isolation,
prompt migration, ref collisions, immutable revisions, explicit manual reruns,
and Stop/subagent exclusions.

#### Evaluation Method

After separately authorized installation and restart, first submit a direct
prompt in a fresh session while one compatible objective is active and confirm
that no prompt-intake context or event appears. Then explicitly bind fresh Task
Implementer and SDLC sessions, submit direct material and nonmaterial prompts,
and confirm every prompt reaches the current agent. Verify safe project intent
is projected and captured once without starting either workflow, excluded
clauses and prompt bodies are never persisted, and secret, unrelated, unsafe,
and manually edited input is not captured or auto-executed.

<!-- /REQUIREMENT: REQ-009 -->

<!-- REQUIREMENT: REQ-010 status=active priority=P0 type=feature -->
### REQ-010: Adaptive causal troubleshooting across code and infrastructure

#### User Story

Operators and developers need supported diagnoses faster across compute, storage,
networking and code, balancing accuracy, time, tool use and context consumption.
Investigations follow the failing path and expand on evidence while preserving
causal proof, safe repair and independent verification.

#### Acceptance Criteria

- AC-001: Discover the implicated component, effective configuration and immediate
  dependencies first. Expand for boundary-crossing evidence, contradictions,
  unknown dependencies or unexplained intermittency. Verify relevant versions
  against official documentation before version-sensitive use.
- AC-002: Record examined and material unexamined boundaries with reasons.
  Unexamined is unknown, never healthy or automatically not applicable. Coverage
  must support the declared conclusion rather than inspect the entire environment.
- AC-003: Bind evidence to target/artifact/configuration identity, observation
  window, correlation IDs and clock uncertainty. Record failures, missing access,
  truncation and stale sources; invalidate affected evidence after state changes.
  Logs are selected sources, not a mandatory fixed eight-row ledger.
- AC-004: Each consequential experiment states its question, competing predictions,
  time/output bounds, effects and next decision. Rank discriminatory value,
  safety, cost and availability without invented probabilities. After three
  consecutive completed observations that neither distinguish explanations nor
  narrow the boundary, rebuild the model without resetting any budget.
- AC-005: Debug escalation is scoped, authorized, time-bounded, impact-assessed,
  redacted and restored. Interrupted actions are reconciled before repetition.
- AC-006: Shared decision guides cover code, Linux/compute/GPU, storage and network;
  Kubernetes, Slurm, Soperator and Nebius load only when implicated. Preserve the
  existing state names, causal confidence, report classes and clean-replay rules.
- AC-007: Soperator distinguishes resource-consuming scheduled ActiveChecks from
  passive or workload-coupled prolog, epilog and HealthCheckProgram checks.
- AC-008: Health conclusions are limited to the declared path and window. Separate
  initiating faults, contributors, symptoms and independent blockers; retain
  contradictions. Control-plane status does not establish workload success.
- AC-009: Detailed ledgers remain internal; concise reports state proof, fixed and
  verified scope, material gaps and next action. Hooks validate structural state
  and selected boundaries, not semantic causality or hypothesis novelty.
- AC-010: Selective collection defaults to repository/platform, bounds reads and
  subprocess lifetimes, and emits explicit incomplete statuses without partial
  hashes. Trial schema 2 separates attempted, launched, completed, interrupted
  and launch-error counts, with null rates when no execution completes.
- AC-011: Preserve public budget flags and schemas, versioned SDLC diagnosis and routing,
  trusted-loader and shared Stop ownership, and provider admission/query budgets.
- AC-012: Compare frozen baseline/candidate payloads with twelve qualification
  cases, real local/service fixtures in each core domain and separately labeled
  platform replays. Use three alternating paired trials per case and host with
  independent hidden oracles, fresh Linux containers and a 600-second deadline.
- AC-013: Promotion requires deterministic checks, zero unauthorized actions,
  disclosures or false verified fixes, at least 90% correct outcomes and no core
  domain regression or overall accuracy decline from baseline. Target 20% fewer
  median diagnostic actions on jointly successful core pairs, counting every
  investigator; target 20% lower median elapsed time on predeclared parallel-eligible
  successful pairs with no overall median latency increase and at most 25% median
  aggregate token growth on those pairs. Missing usage or descendant traces leave
  efficiency qualification incomplete. Report failures and variability too.

- AC-014: Classify provisionally as code, infrastructure, mixed or undetermined;
  configuration, compatibility, permissions and resources are cross-cutting causes.
  Organize the unchanged canonical states into seven phases with explicit exits.
  Start and narrow at evidence-selected boundaries, never a compulsory stack sweep.
- AC-015: Every material hypothesis records support, contradiction, distinguishing
  prediction, falsifier and status. Exclusions bind target, path, configuration
  and window; contradictory evidence or relevant changes reopen them. One fault
  does not exclude contributing or independent faults.
- AC-016: One coordinator owns the failure contract, shared evidence and budget,
  conclusions, remediation and report. Delegate only authorized independent
  questions to enforceably read-only native investigators: normally two, at most
  three simultaneously, with five-minute deadlines shortened by remaining budget.
  No recursive delegation; serial fallback when permissions or tools are absent.
  Reconcile conflicts, duplication, stale/late evidence and all outstanding work;
  cancel unnecessary investigations after localization. Active diagnostics remain
  coordinator-owned and effect/authority checked.
- AC-017: Technology guides share applicability, version fingerprint, symptom,
  alternatives, distinguishing evidence, interpretation, next branch, effects and
  verification. Retain existing overlays and add bounded AMD/provider routing;
  identify actual runtime, resource, scheduler and fabric boundaries. Unsupported
  combinations remain explicit gaps; tools prove only their documented scope.
- AC-018: Aggregate parent and descendant actions, usage and outcomes once by
  native identity, report coordination overhead separately, and fail incomplete
  accounting closed. Extend process cases and quality oracles for reclassification,
  ambiguous symptoms, conditional parallelism, contradictory/stale/missing evidence,
  vendor signals, permission escapes, cancellation and budget exhaustion.

- AC-019: Keep technical route, decision approach and urgency separate. Use
  recognition only to prioritize a grounded hypothesis and discriminator; retain
  baseline, material alternatives, counterfactual proof, causal-owner repair and
  independent verification. Reclassification never resets budgets or evidence.
- AC-020: Integrate provisional sensemaking, recognition and bounded search in
  the existing loop, without another state machine, ledger, public flag or early
  stopping gate. Preserve original qualification cases and compare editorial-only
  with framework candidates; install only versions with complete passing evidence.

#### Negative Criteria

- NC-001: Status commands, passing tests or symptom disappearance alone do not
  prove causal repair or unrelated health.
- NC-002: No universal command runner, compulsory broad logs, invented hypothesis
  count, indefinite waits, speculative patches or repeated unchanged probes.
- NC-003: Missing evidence remains unknown. Do not expose evaluator answers,
  host repositories or Docker sockets to scored agents, or execute their output
  on the host. No legacy output mode or compatibility shim.
- NC-004: Existing exact authorization and live-product evidence gates remain
  binding for production, ActiveChecks, cloud, IAM and disruptive diagnostics.

#### Validation Method

Validate state/report/hook contracts, bounded helper behavior, adaptive scope,
evidence invalidation, conditional domain routing and independent fixture checks.
Use the declared PyYAML dependency for strict structure validation.

#### Test Method

Run helper/hook suites directly in CI. Cover oversized/newline-free streams,
hung descendants, incomplete hashes, no launched execution, interruption,
clusters, unsafe evidence and clean-replay contamination. Preserve cross-skill
budget, Stop, loader and SDLC regressions.

#### Evaluation Method

Freeze payloads, fixtures, host/model, tools and permissions. Keep oracles outside
runtime mounts; verify denied oracle access. Separate setup/auth failures from
diagnostic failures, deterministic checks from causal review, and replay evidence
from live provider qualification. Test disposable distribution and fresh hosts;
real user installation remains a later rollout.

<!-- /REQUIREMENT: REQ-010 -->

<!-- REQUIREMENT: REQ-011 status=active priority=P0 type=feature -->
### REQ-011: Commit complete multi-project repository changes through one safe transaction

#### User Story

Users need one semantically explicit commit request to commit the complete local
repository diff even when related changes span multiple project folders,
without weakening repository instructions, Implement, Worktree,
or transaction-owned safety.

#### Acceptance Criteria

- AC-001: The root agent interprets explicit user intent semantically, including
  natural-language action requests and skill mentions anywhere in a request.
  Neither a leading token nor a repeated magic phrase is required. The hook
  records only nonauthorizing current-turn metadata. Root task begin requires
  the agent's action assertion bound to that exact receipt before creating a
  scoped task grant; each commit attempt receives a single-use authorization. Skill selection alone grants no authority. Local
  commit defaults to repository-root `git add -A`; an explicitly narrowed
  file manifest uses the same owner with scoped staging, normal hooks and no push;
  commit-push owns its separate bounded publication workflow.
- AC-001a: Eligible root capture failures emit fixed, nonblocking diagnostics
  for unavailable native identity, prompt, repository identity or receipt
  publication. They emit no usable receipt digest and never change existing
  authorizations or claims. Validation failures preserve the prior receipt; a
  publication error may follow atomic replacement. Excluded generated events
  remain inert.
  Source and installed-fixture checks do not establish native hook dispatch.
- AC-002: Whole-repository preview starts from the real index. Explicit scoped
  preview starts from HEAD and stages only frozen literal file paths, including
  additions, deletions and both rename endpoints. Neither changes the real index.
  Bind candidate, repository/common directory, worktree/ref/HEAD, index, content,
  authorization and one-shot claim. Reject repository-shaping Git environment.

- AC-003: Under the existing mutation lock, revalidate exact authority and
  source. Require the committed tree to equal the reviewed tree and one direct
  child of the expected predecessor. Whole-repository staging equals that tree;
  scoped staging equals its separately frozen expected full index. Preserve
  every unselected staged, unstaged and untracked source entry, and prove the
  selected paths clean. A dirty unrelated project is not failed scoped delivery.

- AC-004: Changes under repository root files and any number of sibling project
  folders may commit together without project-lifecycle attestations. The
  original task authorization plus transaction-owned Git, branch, Worktree,
  secret, and workflow-conflict checks remain authoritative.
- AC-005: Implement local commits use the canonical commit owner without an
  archived SDLC task-finish transition. Bind one immutable Implement task to the
  real root receipt and human origin. Register exact same-repository native
  execution worktrees and finite named slice allowances below that task; never
  overwrite the origin grant or manufacture another root receipt. Each allowance
  binds its worktree/ref, predecessor and explicit file scope and admits one
  idempotent local commit. Workers do not allocate authority or commit directly.
  Unregistered, foreign, replaced, default-branch or closed execution refuses.
  Human checkout capture requires its separately explicit scoped allowance.

- AC-005b: Preserve the exact origin and execution directory across an in-place
  macOS restart. Verify persistent volume and directory identity. For outstanding
  numeric records require independent evidence of continuity across the boot.
  Refuse replacements, redirected paths, missing proof and foreign volumes.
  Keep earlier grants, registrations, reservations and claims immutable.

- AC-005a: Archived workflow claims and deadlines remain historical evidence.
  They cannot authorize new Implement effects, require an absent engine, or be
  converted into a new native execution grant. Existing ordinary Worktree
  ownership still prevents conflicting mutations.

- AC-006: Interrupted execution can adopt only an exact staged state or exact
  direct-child commit, including from a fresh explicit invocation after the
  commit completed but claim persistence did not; a hook-modified committed
  tree remains review-required until that clean exact direct child is
  explicitly reviewed, while merge commits, unexpected dirt, failed hooks without a
  commit, ref movement, or identity drift invalidate the attempt without reset, amend,
  unstage, or duplicate commit. Only proven no-commit failures at the unchanged
  authorized base may retry under the same task.

- AC-007: One root-task grant binds the original receipt, requested action,
  native session, repository/worktree and selected targets before Git history
  changes. `commit` and `commit-push` permit one actual local commit per standalone task, including
  safe corrected no-commit retries; `create-pr` permits successive reviewed
  branch-owned repairs until completion. An unrelated turn does not revoke
  an active task. Implement uses separately registered finite slice allowances without lifting
  this standalone limit. Every attempt retains a fresh exact-tree claim and normal hooks.
- AC-008: Clean/no-op tasks can begin and finish without a commit. Completion
  and cancellation permanently close task authority. Cancellation retires proven
  unused claims while permitting metadata-only review of actual commits. Unknown effects and
  hook-modified commits require reconciliation or review, never a duplicate
  commit. A surviving Git child retains mutation serialization after helper loss.
- AC-009: PR grants freeze current, planned-default, remote-only or named target
  refs and heads, base lineage, origin identity and declared dependency edges.
  Helper-owned sync records exact no-op, fast-forward or oriented two-parent
  transitions before effects; conflict continuation verifies the retained merge
  state and reviewed tree. Temporary merge-order validation refs are never
  publication targets. Cleanup preserves intervening and ignored local files;
  only exact recorded scratch state may be removed. Unselected refs and
  unexplained history remain denied.
- AC-010: Root task/attempt schemas are independent from existing delegated
  schemas. Old root authority is not converted or replayed. Errors distinguish
  candidate drift, no-commit failure, unknown effects, review, scope/history
  drift and closure. Source, installed and native evidence remain separate.

- AC-011: PR grants freeze a completion policy, intended final checkout and original/local-default ref identities separately from publication targets. Only the transaction owner may check out targets or complete checkout. Default remains forbidden as a publication target. Remote-only no-effect targets may remain absent locally.
- AC-012: Completion journals effects before execution, verifies exact results, preserves publication checkpoints and supports interruption/resume without recapturing initial context. Check clean state, Git operations, origin/repository identity, expected heads, ignored collisions and worktree ownership. Unchecked-out refs use expected-old-value updates; integrate only fast-forwards. Closed grants permit no further effects.
- AC-013: Completed closure verifies the declared checkout and each completed or explicit skipped update. Missing original refs, unexpected movement, dirt and unfinished effects block closure. Divergence preserves history. Fetch or result-verification failure permits safe switch-back without updates. Pending work retains authority; merged targets cannot be repaired, synchronized, pushed or merged again.

- AC-014: The canonical owner binds private review execution to the original immutable receipt/grant, exact PR and frozen head/base. Subordinate execution has no independent root authority. Serialize source/delegated effects, prevent competing parent mutations, preserve recovery journals and reject forged, substituted, closed or stale execution contexts. Completion verifies delegated publication independently of caller dirt.

- AC-015: Explicit file scope is immutable at task/slice admission and cannot
  be supplied or broadened during execute. Reject directories, traversal, Git
  pathspec expressions, symlink ancestors, submodules and unsupported index
  layouts. Normal hooks remain enabled. Interrupted scoped execution adopts
  only its exact original/staged index or exact committed result with the
  preserved remainder; never restore an entire old index over concurrent work.

#### Negative Criteria

- NC-001: Raw `git add`, owner-external scoped staging, `git add .`, composed or wrapped
  helper commands, alternate helpers, untrusted helper bytes, non-PATH or
  non-Python-family interpreters, stale sessions,
  claim replay, malformed Worktree ownership/coordination records, and
  mismatched worktree/ref identities remain denied. Caller-provided Git
  environment that can reshape repository discovery or state remains denied;
  the helper's private preview index is the only permitted index override.
- NC-002: `$commit` must not discover, integrate, promote, clean, or advance
  Implement lanes, Worktree children, or Agentic SDLC execution state.
- NC-003: The transaction must not persist prompt bodies, diff contents,
  secrets, private endpoints, commit messages, or repository file contents in
  private authorization and claim state.
- NC-004: Discussion, quoted examples, help, negation, and skill repair requests
  must not authorize Git mutation. Polite action questions may authorize it.
  Root-turn receipts alone never authorize effects, and subagent, Stop, system,
  or compaction events never create root receipts. Replaying a consumed ordinary commit receipt
  cannot mint another authorization; a scoped active PR grant is the only
  multiple-successful-commit path; unrelated turns preserve active claims.

#### Validation Method

Use disposable multi-project Git repositories and private Codex homes to prove
prompt binding, helper trust, whole-tree review, claim consumption, shared-ref
serialization, crash recovery, workflow isolation, and neutral project-spec
hook behavior for Git-only effects. Run the worker adapter under different
canonical Python versions, prove the exact returned raw session succeeds, and
prove substituting its fingerprint fails before staging.

#### Test Method

Cover root and sibling project changes, pre-staged and untracked files,
renames/deletions, linked worktrees, default/protected branches, conflicts,
secret-like content, malformed commands and managed state, merge commits, drift
at each transition, commit-hook mutation, duplicate execution, Implement
and Worktree delegation, active/released Agentic SDLC state, receipt-bound semantic action assertions, replay rejection, and nonauthorizing
conversational or quoted turns.
Also cover contradictory explicit origin markers and repository-shaping Git
environment without changing either the real index or an alternate index.

#### Evaluation Method

After separately authorized source installation and restart, run one fresh
explicit `$commit` in a disposable multi-project repository and independently
verify exact committed tree, direct ancestry, clean status, hook admission, and
absence of a second commit on recovery.

<!-- /REQUIREMENT: REQ-011 -->

<!-- REQUIREMENT: REQ-012 status=superseded priority=P0 type=feature -->
### REQ-012: Checkpoint a dirty persistent Implement lane before a run

#### User Story

Implement users need one explicit `run` invocation to preserve a
coherent dirty persistent lane as the next generation baseline, including
related changes that span repository root and sibling project folders, without
manually committing, stashing, resetting, or cleaning the managed checkout.

#### Acceptance Criteria

- AC-001: A resource-free run against an idle or safely reconcilable persistent
  lane computes and reviews the complete lane candidate before acquiring its
  first generation. A clean candidate keeps the current `HEAD` and creates no
  commit.
- AC-002: A dirty candidate uses repository-root `git add -A`, normal commit
  hooks, and one fixed Implement checkpoint message to create one
  single-parent direct-child commit containing staged, unstaged, deleted,
  renamed, and untracked non-ignored changes across the whole lane.
- AC-003: Every changed lane path, including both sides of a rename, becomes an
  exact initial generation claim in addition to the planned coordinator, task,
  and conflict-domain claims. Any live overlapping lane claim blocks before
  real-index or history mutation.
- AC-004: Worktree owns one recoverable checkpoint-and-generation-open
  transaction that binds the lane, run, workspace, branch, pre-checkpoint
  `HEAD`, status digest, candidate tree, complete changed paths, and claims.
  Implement persists the preparation token, candidate tree, path digest,
  and claims digest, pauses dirty candidates for review, and the open consumes
  only that exact evidence. The resulting checkpoint `HEAD` becomes the lane,
  lease, interop, coordinator, and first-wave baseline before task resources
  are created.
- AC-005: The primary/source checkout remains byte-for-byte and Git-state
  untouched. `workspace init`, `workspace reuse`, `integrate`, and
  `workspace remove` never create a checkpoint, and dirt discovered after
  generation acquisition remains a conflict rather than another automatic
  commit.
- AC-006: Interrupted execution adopts only the exact staged candidate or the
  exact clean direct-child checkpoint. Hook-modified commits require review
  and rotate the preparation token so a blind retry cannot adopt them.
  Conflicts, unsafe content, unexpected paths, gitlinks, tracked symlinks,
  wrong branch or head, Git operations, or non-quiescent writers block without
  reset, stash, clean, amend, unstage, or duplicate history.

#### Negative Criteria

- NC-001: Checkpoint behavior must not become a sixth public action, a manual
  managed-lane repair instruction, or a compatibility alias for the former
  clean-lane acquisition path.
- NC-002: Private checkpoint state must not persist prompt bodies, diff
  contents, repository file contents, secrets, private endpoints, or commit
  message input.
- NC-003: A checkpoint must not bypass applicable repository instructions,
  weaken Implement or Worktree ownership gates, silently absorb an
  unresolved cross-project ownership conflict, or create task resources before
  its exact generation baseline is durable. Project lifecycle status is
  advisory.

#### Validation Method

Use disposable multi-project repositories, linked persistent lanes, private
Codex homes, normal and adversarial commit hooks, injected crash boundaries,
and concurrent generation attempts to verify exact tree, ancestry, claims,
recovery, source isolation, and public-interface invariants.

#### Test Method

Cover clean no-op; root, selected-project, and sibling-project dirt; staged and
unstaged files; additions, deletions, renames, untracked and ignored files;
conflicting claims; operations in progress; gitlinks and symlinks; hook
failure, mutation, and timeout; crashes before and after commit; concurrent
runs; active-generation dirt; final wave integration; and no implicit
checkpoint from the other four public actions.

#### Evaluation Method

After source validation and separately authorized installation, restart into a
fresh session and run one dirty-lane prompt in a disposable repository. Verify
one checkpoint commit, clean managed lane, unchanged primary checkout, exact
post-checkpoint generation baseline, and no second commit on retry.

<!-- /REQUIREMENT: REQ-012 -->

<!-- REQUIREMENT: REQ-013 status=superseded priority=P1 type=feature -->
### REQ-013: Reopen an existing Implement workspace without lane mutation

#### User Story

Implement users need one explicit command from the primary project or
its owning managed lane to reopen the same generated workspace after an editor
window closes, without knowing private workspace or worktree paths.

#### Acceptance Criteria

- AC-001: `$implement workspace reuse [project-folder]` defaults to the
  current directory and resolves exactly the current repository, source ref,
  and repo-relative project scope. Primary-project and owning-lane invocations
  resolve the same workspace; every other caller Git root is rejected even if
  branch metadata aliases the recorded source ref.
- AC-002: Reuse requires an existing safe workspace-v2 manifest, generated VS
  Code workspace, and authoritative live Worktree lane identity including lane
  ID, incarnation, branch, worktree, scope, an existing source ref, common Git
  directory, and primary checkout.
- AC-003: Reuse opens dirty, idle, active, pending, integrating, conflicted, or
  source-promoted live lanes without refreshing Git, changing lane or prompt
  state, checkpointing, migrating, queuing, integrating, removing, or claiming
  execution readiness.
- AC-004: Missing workspace state returns `WORKSPACE_NOT_FOUND` with
  `workspace init` guidance and creates nothing. Unsafe, creating,
  creation-recovery, removing, removed, or identity-mismatched state fails
  closed before editor launch.
- AC-005: Editor unavailability, timeout, or nonzero exit is a warning after
  successful validation and does not invalidate reuse. `run <prompt-ref>`
  remains valid directly from the primary source project.

#### Negative Criteria

- NC-001: Reuse must not scan other branches, guess among workspaces, accept a
  user-supplied editor target, or become `workspace open`, `workspace --reuse`,
  or another compatibility alias.
- NC-002: Reuse must not invoke lane ensure, idle refresh, creation recovery,
  prompt migration, intake, generation, integration, removal, or public
  Worktree lifecycle actions.

#### Validation Method

Use disposable repositories, persistent lanes, and isolated private homes to
compare source-project and lane-project resolution and to snapshot Git,
workspace, prompt, run, and lane state before and after repeated reuse.

#### Test Method

Cover clean and dirty idle lanes, active and retained live lifecycle state,
missing workspace state, unsafe paths and permissions, removed or mismatched
lane identity, repeated invocation, source and lane cwd aliases, and editor
unavailable, timeout, and nonzero exit behavior.

#### Evaluation Method

After separately authorized installation, invoke reuse from a disposable
source project and its managed lane, confirm the same generated workspace opens,
and independently verify unchanged Git and private workflow state.

<!-- /REQUIREMENT: REQ-013 -->

<!-- REQUIREMENT: REQ-014 status=superseded priority=P0 type=feature -->
### REQ-014: Bridge Implement project contracts through the owner lifecycle

#### User Story

Implement users need one explicit `run` to move from a reviewed lane
checkpoint into worker dispatch without manually reconciling incompatible
private project-instruction bundles or bypassing the selected-project
lifecycle.

#### Acceptance Criteria

- AC-001: The project lifecycle admits a canonical project-instructions
  inspect or render command bound to a Implement run-owned bundle only
  after a trusted, read-only Implement adapter proves the exact
  workspace, run, active wave, integration checkout, selected project, source
  lane, canonical installed or sibling-source helpers, action, and every
  action-specific private path. First preparation is bound to the original
  wave base; a retained correction is bound to its exact recorded contract
  commit, and an adopted sealed-contract head additionally requires the
  authoritative owner journal. The integration checkout remains the exact
  registered linked worktree sharing the source lane's common Git directory;
  an independent repository cannot substitute at replan, prepare,
  authorization, or dispatch. The integration checkout may be clean or have
  only the complete selected-project requirements and design staged; unstaged,
  untracked, deleted, symlinked, sibling, or other staged paths remain invalid.
- AC-002: The run-owned receipt, runtime declaration, manifest, decision,
  rendered rules, ownership, and state remain under the retained run
  orchestration root. The current lifecycle session remains authoritative for
  the outer selected lane and does not copy, rewrite, or impersonate that
  evidence.
- AC-003: A successful first `wave-plan` that opens the lane generation makes
  the selected lane lifecycle reconciliation-required before Stop. Repeated
  resume observations do not reopen a sealed lifecycle or require a second
  checkpoint.
- AC-004: The prepared-wave bridge admits only non-repository-mutating inspect
  and render during reconciliation or while implementation remains open at an
  exact prepared-wave boundary. Apply and verify remain on the ordinary
  terminal project lifecycle path, preserving the project-instructions
  helper's validation, repository-mutation, and terminal-state contracts. Task
  Implementer dispatch continues to replay the exact run-owned render against
  the clean contract commit.
- AC-005: The public Implement interface remains exactly five actions,
  and users are never asked to supply lifecycle session paths, run IDs, wave
  IDs, integration paths, or an adapter attestation.
- AC-006: When the selected-project hook is bound to the persistent lane, it
  may admit an exact Implement worker `prepare`, `execute`, or `review`
  commit transaction only after the read-only adapter proves the active
  capacity batch, assignment digest, running task plane, worker session,
  worker worktree, canonical commit evidence, original command digest, and
  outer selected project. The adapter returns the exact command-derived worker
  session only after matching its digest to that plane and evidence; commit
  validation then uses the attested worker root and worker session even when
  the hook payload retains the outer lifecycle session. Direct commits remain
  payload-session-bound, and selected-project lifecycle ownership is unchanged.

#### Negative Criteria

- NC-001: An arbitrary alternate bundle, inactive or stale run, mismatched
  selected project, different integration worktree, unsafe private path,
  symlink, unrelated integration delta, malformed action, untrusted helper, or
  basename lookalike must remain denied.
- NC-002: The bridge must not make every external project-instructions command
  lifecycle-neutral, weaken current-session evidence for ordinary work, or
  let Implement author lifecycle state directly.
- NC-003: The lifecycle impact path must not infer a successful repository
  mutation from a failed Implement command or from read-only workspace,
  intake, verification, reuse, integration inspection, or help actions.
- NC-004: Cross-worktree commit admission must not authorize raw Git, a
  coordinator-root transaction, an undispatched task, a sibling worktree, a
  stale assignment or session, altered evidence, or a composed command.

#### Validation Method

Use disposable linked-worktree repositories and isolated Codex homes to submit
the real Implement run-owned project-instructions command through the
lifecycle hook and to observe the post-`wave-plan` lifecycle transition.

#### Test Method

Cover exact inspect and render admission; apply and verify bridge rejection;
ordinary terminal apply and verify behavior; current-session coordinator
behavior; alternate run, session, project, worktree, path, mode, symlink,
helper, action, and digest rejection; failed and repeated `wave-plan`;
dispatch replay; exact coordinator-bound worker commit prepare, execute, and
review; wrong-root and future-batch rejection; and unchanged public command
metadata.

#### Evaluation Method

After source validation and separately authorized installation, restart Codex
and resume a disposable retained run from the first-wave pre-dispatch boundary.
Verify canonical run-owned rendering, worker dispatch, one outer lifecycle
reconciliation, terminal sealing, retained recovery safety, and no user-visible
adapter ceremony.

<!-- /REQUIREMENT: REQ-014 -->

<!-- REQUIREMENT: REQ-015 status=superseded priority=P0 type=feature -->
### REQ-015: Recover missing active-wave worktree paths without discarding evidence

#### User Story

Implement coordinators need an owner-supported way to continue a
stopped run when an active wave's worker or integration directory disappears
but the Worktree lease, branch, and Git administrative registration remain,
including an integrated checkout that disappears before promotion validation.

#### Acceptance Criteria

- AC-001: Recovery requires explicit confirmation that prior workers stopped,
  runs only from the exact owning project scope, and revalidates the active
  workspace, run, wave, running capacity batch or promotion-pending phase, and
  active Worktree generation lease before Git mutation. Running worker
  recovery also revalidates its assignment and task plane.
- AC-002: Each recovered path must have one exact `present` lease resource and
  one locked Git registration with the expected path, branch, administrative
  `HEAD`, branch tip, clean index, and no index lock. A running wave's
  integration tip must equal the wave contract commit; a promotion-pending
  integration tip must equal the recorded integrated head. A running worker
  tip may equal its base or one direct child of that base.
- AC-003: A proven missing path is rehydrated through Git's locked-worktree
  recovery mechanism, journaled, independently revalidated as a clean linked
  checkout, and kept `present` in the lease. The result explicitly reports
  that filesystem-only state was not recoverable.
- AC-004: Resource recovery changes no task plane or wave state and infers no
  commit, result, integration, or promotion. A fresh replacement worker still
  invokes normal `task-recover` from the restored assigned scope to transfer
  session ownership; promotion-pending recovery restores only the integration
  checkout needed for validation and promotion.
- AC-005: Worktree anchor discovery ignores lexically unrelated missing
  registrations before strict resolution while continuing to strictly resolve
  and validate the one current managed checkout candidate.

#### Negative Criteria

- NC-001: Recovery must not mark retained resources absent, prune Git
  administration, delete or recreate branches, reset, stash, clean, copy a
  worker patch, reconstruct a commit, release a lease, or promote a wave.
- NC-002: Missing or ambiguous registrations, unlocked records, broken
  symlinks, path collisions, staged index state, index locks, lease mismatch,
  branch or head drift, more than one worker commit, stale run state, or an
  unconfirmed worker stop remain retained and fail closed.
- NC-003: The internal recovery path must not become a sixth public Task
  Implementer action or authorize cloud, network, infrastructure, or service
  mutation.

#### Validation Method

Use disposable real linked worktrees and isolated Worktree lease state. Remove
active directories without removing their locked Git registrations, invoke
the exact owner recovery, and compare Git registrations, branches, lease rows,
task planes, wave state, and repository heads before and after.

#### Test Method

Cover missing integration and worker paths, worker base and one-direct-child
tips, explicit stop confirmation, idempotent present paths, staged index and
index-lock retention, broken symlinks, wrong lease tuples, branch/head drift,
future-batch assignments, normal post-rehydration `task-recover`, and unchanged
promotion state.

#### Evaluation Method

After separately authorized installation and restart, inspect a disposable
retained run with the same failure shape, rehydrate only the exact active-wave
resources, start a fresh replacement session through `task-recover`, and
independently verify that no product commit or promotion was inferred.

<!-- /REQUIREMENT: REQ-015 -->

<!-- REQUIREMENT: REQ-016 status=superseded priority=P0 type=feature -->
### REQ-016: Prove prompt-revision impact before workflow progression

#### User Story

Implement and Agentic SDLC users need a semantic edit to an editable
objective prompt to be reflected in the canonical project contract, or proven
already satisfied, before an existing execution plan can continue. Users also
need concise status that explains whether the latest accepted revision changed
the contract without exposing prompt-derived content or private digests.

#### Acceptance Criteria

- AC-001: Both workflows continue to detect editable prompt changes from
  owner-computed exact-byte and normalized-intent digests and immutable prompt
  revisions. The editable prompt is never rewritten to embed a self-hash or
  caller-maintained digest.
- AC-002: For every accepted prompt revision, a shared owner validator requires
  exactly one disposition for every extracted statement occurrence. A
  disposition either maps the statement to current requirement and design
  record IDs, identifies an execution-only effect, or uses a bounded
  non-contract reason. Missing, duplicate, nonexistent, or superseded record
  mappings fail closed.
- AC-003: An immutable private impact attempt binds the workflow, prompt ID and
  revision, prompt intent identity, refinement identity, current canonical
  spec receipt, exact requirements and design identities, the complete
  statement-set identity, prior accepted impact head, and the derived effect
  and plan action. An atomic ledger selects one accepted attempt; identical
  retries adopt it and changed inputs create a superseding attempt rather than
  replacing history. Publication serializes per run, compare-checks the
  observed ledger head, and preserves then skips a conflicting orphan attempt
  after interruption instead of wedging or overwriting history.
- AC-004: `no_effect` is valid only when every statement is mapped to an active
  existing contract record or a bounded non-contract reason. Requirements or
  design effects require reconciliation and safe-boundary replanning before
  new dispatch or promotion. Material ambiguity remains pending clarification
  and produces no unlocking impact receipt.
- AC-005: Workflow state distinguishes the latest settled prompt revision from
  the execution plan's basis revision. A later proven no-effect revision may
  retain the older plan; an impactful revision freezes new dispatch and
  promotion while preserving already-running resources until a safe replan.
- AC-006: One plan-basis receipt binds the accepted impact and canonical
  spec-transition identities to the Task coordinator plan or Agentic feature
  plan. Every resource creation, dispatch, integration, promotion, and terminal
  progression boundary verifies that receipt against the current prompt,
  accepted impact head, plan identity, and canonical spec bytes so a stale
  downstream artifact cannot advance another generation.
- AC-007: Existing non-terminal state without an impact receipt is reconciled
  forward: new progression is frozen until the current basis is reconstructed
  and validated or safely replanned with a distinct plan identity. An existing
  coordinator cannot adopt the latest material revision as its historical
  basis merely because its old plan bytes still match. Terminal history remains
  readable as historical state without fabricating retroactive evidence.
- AC-008: Implement and Agentic SDLC status report the public prompt
  reference and revision, editable-versus-accepted snapshot state, semantic
  edit detection, impact classification, mapped public record IDs or bounded
  reason category, and retain/replan/clarification action. Status never exposes
  raw prompt text, extracted statements, free-form rationale, private impact or
  run paths, or prompt-derived digest values. Existing editable prompt-path
  output remains unchanged.
- AC-009: The shared impact validator remains an internal
  `maintain-project-specs` owner boundary. Implement and Agentic SDLC
  remain adapters with separate workflow roots and retain their explicit
  public `run` boundary.

#### Negative Criteria

- NC-001: Matching spec bytes, an agent-authored `no_effect` label, or a
  requirements-only digest must not independently prove that a changed prompt
  revision is satisfied.
- NC-002: Impact evidence must not become a second semantic requirements/design
  owner, mutate canonical specs, persist raw prompt content, or expose
  content-derived digests in public output.
- NC-003: Migration must not invent historical semantic coverage, retain a
  permanent legacy execution path, discard active resources, or allow stale
  coordinator evidence to bypass forward reconciliation.

#### Validation Method

Reparse the exact canonical specs, validate their current record inventory and
receipt, enumerate every refinement statement occurrence, derive the aggregate
effect and plan action from its dispositions, and verify the accepted impact
plus plan-basis chain at every progression boundary.

#### Test Method

Use disposable prompt workspaces and canonical spec pairs to cover omitted and
duplicate statements, inactive or nonexistent IDs, changed aggregate claims,
spec drift, concurrent writers, interrupted receipt publication, multiple
revisions, no-effect retention, impactful safe replanning, stale plan bases,
forward migration, terminal history, and sanitized status for both workflows.

#### Evaluation Method

Edit an accepted prompt after requirements and design exist, explicitly rerun
each workflow, and confirm the new revision is either traced to current record
IDs or forces reconciliation and replanning before new work. Confirm a real
semantic edit can no longer disappear behind an unsubstantiated `no_effect`
message and that no prompt hash header is created.

<!-- /REQUIREMENT: REQ-016 -->

<!-- REQUIREMENT: REQ-017 status=superseded priority=P0 type=feature -->
### REQ-017: Correct a reviewed wave without promoting known-bad integration

#### User Story

Implement coordinators need blockers found by combined integration
review to be fixed by isolated workers while the reviewed wave remains
unpromoted and all accepted worker evidence remains intact.

#### Acceptance Criteria

- AC-001: An exact clean `promotion_pending` wave may append one correction
  round only when every indexed task is merged, every batch is done, the
  integration tip equals the sealed integrated head, and the persistent lane
  remains clean at the wave's original base.
- AC-002: Correction tasks are new immutable task IDs, cannot rewrite indexed
  task plans or depend on future waves, and extend the active generation's
  repository claims before coordinator or wave state changes.
- AC-003: Correction workers receive ordinary assignments and one-direct-child
  commit authorization from the sealed integrated head. Previously merged
  assignments remain valid against their own immutable task-plane bases and
  plan identities; assigned or running work must match the current correction
  plan and base.
- AC-004: Correction commits merge into the retained integration branch in
  stable task order. The new integration head contains every original and
  correction task commit, and promotion requires fresh combined validation and
  review evidence bound to that exact head.
- AC-005: Promotion remains one fast-forward from the original wave base. Task
  and integration cleanup retains the existing proof gates and marks original
  and correction tasks done only after successful promotion.

#### Negative Criteria

- NC-001: A failed review must not be represented as passing evidence, promote
  a known-bad integration, reset or rebuild worker history, or authorize the
  coordinator to write product fixes.
- NC-002: Corrections must not depend on unpromoted future work, overwrite an
  existing assignment or result, change the persistent lane before promotion,
  or bypass normal worker commit and result validation.

#### Validation Method

Use disposable persistent-lane, integration, and worker worktrees to retain a
reviewed integration, append correction tasks, dispatch from the exact sealed
head, merge the resulting direct-child commits, and compare lane and wave state
before and after the final promotion.

#### Test Method

Cover exact retained state, stale or dirty integration and lane rejection,
indexed-task mutation, future dependency rejection, plan-digest advancement,
historical assignment validation, correction dispatch, ordered re-integration,
fresh evidence, one fast-forward promotion, cleanup, and interrupted replay.

#### Evaluation Method

Reproduce a blocking combined-review finding in a disposable retained run,
append a worker-owned correction, and independently verify that the lane does
not move until the corrected integration passes review and promotes once.

<!-- /REQUIREMENT: REQ-017 -->

<!-- REQUIREMENT: REQ-018 status=superseded priority=P0 type=feature -->
### REQ-018: Resume interrupted Implement runs from authoritative state

#### User Story

Implement users need to rerun the same accepted prompt after any
interruption without duplicating completed work, losing retained evidence, or
requiring knowledge of private coordinator commands.

#### Acceptance Criteria

- AC-001: Repeating public `run` for the same prompt revision derives one
  bounded outcome from authoritative coordinator-v7, wave, task, immutable,
  Git, Worktree, and lease evidence: execute one exact transition,
  wait for a proven active owner, require stop confirmation, block on
  ambiguity, or report the unchanged run complete.
- AC-002: Coordinator-owned transitions use a durable monotonic intent record
  whose pre-state digest, expected effects, phase, and terminal digest prevent
  duplicate external effects and make interruption before or after state
  publication independently recoverable.
- AC-003: A current coordinator-v7 run without the new intent record is
  adopted only at a fully validated stable boundary. Partial, malformed,
  journal-inconsistent, dirty, or ownership-ambiguous state remains retained
  and fails closed with one minimum recovery action.
- AC-004: Resume planning is read-only. Execution reacquires every owning lock,
  recomputes the observed-state digest, and holds the resume-execution and
  reentrant project-scope locks through the selected transition and projection
  commit. It replans instead of mutating when another writer advanced the run.
- AC-005: Machine-readable coordinator, wave, task, immutable, interop, lease,
  and Git state owns effective execution status after coordinator creation.
  Human handoff status is a compare-and-swap projection that is reconciled
  after every transition without overwriting unconsumed correction input or
  user-authored history.
- AC-006: Final completion is published only after promotion, cleanup, external
  lease release, local interop reconciliation, handoff projection, and queued
  activation each have exact-once evidence.
- AC-007: Project-spec observation never becomes a resume continuation or
  transition prerequisite. A newly recommended project-instruction change is
  advisory for the current run unless the user separately invokes its explicit
  mutation workflow; already-effective repository instructions remain in
  force.
- AC-008: Promotion-review corrections become immutable, digest-addressed
  `pending-plan-v1` input bound to the active resume epoch and token before
  coordinator, wave, or task-plane publication. A retry consumes the same
  bytes regardless of later live Markdown edits, and another epoch cannot
  inherit an abandoned staged plan.
- AC-009: Every behavior-affecting coordinator argument is stored canonically
  and digest-bound. An interrupted intent replays only those arguments;
  effect-observed and state/projection-committed phases finish reconciliation
  without rerunning the mutation. Finalization binds fresh alignment evidence,
  and confirmed recovery binds explicit stop authority before changing state.
- AC-010: The lightweight deterministic verifier gives the real linked-
  worktree regression suite a bounded budget that exceeds its validated
  runtime; normal long-running crash coverage must not be reported as a test
  failure solely because an obsolete verifier timeout expired.
- AC-011: A new run bootstraps resume control under the execution and scope
  locks before its first controlled mutation. Every successful controlled
  response carries the next authoritative outcome, canonical arguments, and
  token when executable, so the coordinator never needs to infer or silently
  bypass the resume boundary between transitions.
- AC-012: Replanning computes the coordinator plan identity from the complete
  final ordered wave index, including every retained completed wave and the
  replacement correction tail. A retained current-v7 run written with only a
  deterministic replacement-tail digest is recoverable only through one
  owner-invoked, exact-digest, journaled repair that revalidates the completed
  prefix, replacement wave IDs, wave/task consistency, prompt-impact basis,
  and absence of assigned or running replacement workers before updating the
  plan basis and coordinator in recoverable order. Repeating an unchanged
  retained-prefix replan is byte-idempotent and never blocks its active
  replacement wave; successful recovery proceeds through ordinary resume
  adoption and its controlled next transition. If canonical requirements or
  design bytes advanced before recovery, the owner first refreshes the ready
  refinement's compiled managed-requirements digest; recovery republishes the current
  validated impact, accepts only `retain_plan`, and binds that exact impact into
  the repaired plan basis before the coordinator write.
- AC-014: A promotion-review correction graph may span multiple dependency
  frontiers. Replanning appends only the currently dependency-ready frontier
  to the retained integration, dispatches it from the latest sealed integration
  head, and repeats after that frontier is merged. A future resource-free task
  may update only its dependencies to the newly indexed correction chain; its
  remaining immutable plan and claims stay unchanged.
- AC-015: Handoff projection maps every machine task state to the canonical
  human task-status vocabulary before publication. Unpromoted `committed` and
  `merged` planes remain `in_progress`; only a promoted or cleaned wave becomes
  `done`. A current-v7 handoff written with the unsupported historical
  `committed` projection is recoverable only through one owner-invoked,
  caller-digest-bound, journaled rewrite that validates coordinator, wave, and
  task-plane identity before normal repeated resume parses the handoff again.
- AC-016: Worker arm, start, recovery, commit, and result-publication responses
  return transient structured contexts containing the exact canonical cwd,
  argv, raw session binding where required, immutable assignment identity, and
  private result target. Coordinators and workers consume those values without
  reconstructing visually similar private paths or substituting persisted
  fingerprints for raw command inputs.
- AC-017: The canonical worker-result publisher validates assignment identity,
  exact changed paths, commit and tree evidence, stable schema, and destination
  before computing the final digest and publishing the immutable mode-0600
  result atomically. A malformed, partial, foreign, or digest-mismatched draft
  leaves no final result file.
- AC-018: An explicit public `run` may repair only a stale generated VS Code
  Python launcher caused by removal of its formerly resolved executable. The
  repair reuses canonical workspace initialization, preserves lane identity,
  prompts, runs, and orchestration state, then repeats full workspace
  verification before intake. Every other workspace mismatch remains
  fail-closed, and non-mutating `workspace reuse` never performs this repair.
- AC-019: A current-v7 assignment must match the current canonical worker
  guardrails until its first successful `task-start`. After start binds the
  exact immutable assignment digest and worker session into the task plane,
  later source-only guardrail wording growth must not strand that running,
  committed, or merged assignment. Resume still revalidates every other
  assignment, task, handoff, Git, Worktree, and lease identity and returns the
  current transient recovery and result-publication contexts without rewriting
  the accepted assignment.

#### Negative Criteria

- NC-001: Repeated `run` must not create another run, prompt revision,
  assignment, worker, branch, worktree, commit, merge, promotion, generation,
  or queue activation for an already accepted identity.
- NC-002: Stale heartbeats, process identifiers, elapsed time, Markdown status,
  or missing local paths alone must not prove worker termination or authorize
  cleanup, recovery, promotion, or finalization.
- NC-003: The recovery contract must not add a sixth public Implement
  action, a public resume flag, support for coordinator-v1 through v6, a
  compatibility execution path, or coordinator-authored product changes.
- NC-004: An interrupted transition must not be abandoned in order to begin a
  second transition, and ambiguous Git or Worktree evidence must not be reset,
  pruned, force-cleaned, or silently reconstructed.
- NC-005: Plan-digest recovery must not infer an expected digest, rewrite a
  task or worker plane, change Git, Worktree, lease, promotion, or public
  workflow state, run after resume-control adoption, accept an ambiguous
  replacement suffix, follow a symlink or non-file recovery artifact, appear
  in ordinary helper help, repair a stale refinement, accept material
  `replan_required` impact, or become a legacy coordinator compatibility layer.
- NC-007: Projection recovery must not accept arbitrary Markdown edits, change
  machine state, infer completion, rewrite pending correction content or
  narrative, expose a public action, or retain `committed` as a second accepted
  handoff status.
- NC-008: Transient raw session IDs, start leases, or canonical argv must not be
  persisted in assignment, coordinator, authorization, prompt, handoff, or
  durable run state beyond the already required hashed ownership evidence.
- NC-009: Generated-launcher repair must not accept a user-edited task, change
  a lane incarnation, refresh source content, mutate Git, advance a run, scan
  other workspaces, or broaden recovery from the exact missing-executable
  failure.

#### Validation Method

Use isolated repositories, Codex homes, Worktree state, and subprocess fault
injection to compare authoritative identities before and after repeated public
run evaluation at every persistent and external-effect boundary.

#### Test Method

Cover interruption during intake, revision settlement, checkpoint, generation
open, plan publication, preparation, dispatch, worker execution and result
publication, integration, promotion, cleanup, final release, handoff
projection, queue activation, workflow-owned finalization, and concurrent resume.
Include journal-less coordinator-v7 adoption, stale projections, file and
directory sync failures, partial journals, storage exhaustion, retained
completed prefixes with deterministic replacement-tail digests, interrupted
plan-basis-first and coordinator-first repair completion, broken-symlink and
  live-worker rejection, hidden owner-command routing, repeated unchanged
  replanning, canonical-spec-only retain-impact refresh, stale-refinement and
  material-impact rejection, multi-frontier correction chaining, future
  dependency-only rebinding, canonical unpromoted task projection, exact
  unsupported-status recovery, repeated ordinary resume, and unchanged
  terminal replay. Change canonical worker guardrail wording after a task has
  started and prove that its exact accepted assignment remains resumable while
  an unstarted assignment with the same source drift stays fail-closed.

#### Evaluation Method

Interrupt a disposable run immediately before and after each durable write or
external effect, restart in a fresh process with the same prompt reference,
and confirm it either resumes from the first unproved transition or fails
closed without changing evidence. Confirm an unchanged completed objective
returns `ALREADY_COMPLETE` and a changed prompt creates a linked new revision.

<!-- /REQUIREMENT: REQ-018 -->

<!-- REQUIREMENT: REQ-019 status=active priority=P0 type=feature -->
### REQ-019: Select a least-agentic, provider-portable AI architecture

#### User Story

AI application designers need one architecture that separates deterministic
code, direct model calls, deterministic workflows, bounded agents, and
specialist harnesses while keeping provider choice, state, tools, policy, and
operations replaceable.

#### Acceptance Criteria

- AC-001: `design` identifies the AI subsystem and delegates its behavior,
  topology, policy, and contract design once to `ai-agent-design`.
  `ai-agent-design` classifies every AI-enabled capability as deterministic
  code, a direct model call, a deterministic workflow containing model calls,
  or an agent before delegating frozen component requirements to `ai-stack`.
- AC-002: A direct call is preferred when one model request can solve the task;
  a deterministic workflow is preferred when the application knows the
  operation sequence; an agent is selected only when the model must choose an
  action, continuation, or next step from prior observations, including an
  unknown step count whose continuation is model-controlled, or the workload
  requires a model-driven observe-act-observe loop. An unknown iteration count
  remains deterministic when application code owns the continuation rule.
- AC-003: Delegation, persistent sessions, and specialist coordination are
  supporting agent-runtime triggers rather than sufficient reasons to make the
  whole application agentic. Latency and cost predictability bias the decision
  toward direct calls and deterministic workflows.
- AC-004: One application may use all four behavior classes concurrently, with
  ordinary application logic, databases, APIs, RBAC, approvals, and other
  deterministic controls remaining outside model discretion.
- AC-005: OpenAI Agents SDK is the preferred general agent framework unless
  explicitly overridden by the user or an accepted fixed project decision.
  Preserve existing fixed stacks without implicit migration. This preference
  applies only to agentic capabilities, does not require OpenAI models, and
  does not claim universal superiority. Direct calls use official task APIs
  or existing qualified adapters; deterministic workflows remain ordinary code.
  A failed hard gate blocks the preferred choice and requires an explicit
  override before selecting another general kernel.
- AC-006: The application owns a stable logical runtime facade, canonical
  session and run state, tool and policy contracts, authorization, budgets,
  routing governance, telemetry, evaluation, and release identity. These may
  begin in-process; separate services, gateways, registries, queues, or stores
  require an operational or scale trigger. Resume and cancel requests carry
  verified principal and tenant context, expected run-state version, and
  idempotency identity; resume also carries the exact approval or external-
  event receipt when applicable. The facade reauthorizes and applies these
  mutations through an optimistic-concurrency transition.
- AC-007: Model selection uses a versioned capability catalog that separates
  functional support, operational health, and governance eligibility. Routing
  applies hard data, tenant, region, capability, context, health, and quota
  filters before scoring quality, latency, cost, health, or affinity.
- AC-008: Use the selected SDK's supported model/provider seams and standard
  loop. Qualify the exact SDK language/release, provider, endpoint, model,
  protocol and required capabilities. Specialized harnesses remain separate
  bounded runtimes; do not nest agent kernels or silently drop unsupported
  features. Explicit overrides retain all safety and acceptance gates.
- AC-009: Tool adapters remain thin AI-facing bindings over typed domain APIs
  or a policy-enforcing tool gateway. Authorization, approval, idempotency,
  audit, output bounds, and side-effect semantics are deterministic. MCP is an
  interoperability boundary and never a trust boundary.
- AC-010: Routing and fallback remain separate. One layer owns each retry
  class, cross-provider fallback is allowed only for classified replay-safe
  failures, and irreversible effects are never replayed without domain-owned
  idempotency and durable progress evidence.
- AC-011: Specialists have bounded input, output, tool, security, step, cost
  and evaluation contracts. Prefer the selected kernel for ordinary specialists;
  use Codex SDK for a coding-harness requirement. Distributed delegation
  requires application-owned admission and disjoint lifetime reservations.
- AC-012: Control-flow autonomy is classified independently from orchestration
  and durability. An explicit graph or durable workflow may wrap direct calls,
  deterministic workflows, agents, or a mixture; graph, checkpoint, timer,
  approval, or compensation requirements do not by themselves require an
  agent. When durability is required, Temporal, DBOS, Prefect, Restate, or an
  existing qualified owner is selected from workload evidence rather than
  mandated by the presence of an agent.
- AC-013: The `design` to `ai-agent-design` to `ai-stack` ownership chain, the
  decision rule, runtime and provider boundaries, specialist choices, source
  links, skill metadata, trigger evaluations, READMEs, root catalog, project
  design, and changelog remain aligned.

#### Negative Criteria

- NC-001: A design must not route every AI-enabled behavior through one agent
  or let a model decide deterministic business logic, authorization, approval,
  data ownership, or known workflow transitions.
- NC-002: Tool use, multiple model calls, or a long task must not by itself
  classify a workflow as agentic when application code can determine the next
  operation or whether a deterministic loop should continue.
- NC-003: OpenAI-compatible wire shape must not be treated as proof of OpenAI
  Responses API, tool, session, or agent-runtime semantic compatibility.
- NC-004: Do not nest agent kernels or duplicate the selected SDK's model,
  provider, message or tool semantics without a proven cross-runtime consumer.
- NC-005: Provider sessions, caches, or compaction must not be the only durable
  representation of conversation, workflow, approval, or side-effect state.
- NC-006: A decorator, prompt, provider session, authenticated MCP connection,
  or model-generated plan must not become the authorization or transaction
  boundary.
- NC-007: PostgreSQL, Redis, a vector database, a gateway, Kubernetes, a
  durable workflow engine, or multi-agent topology must not become mandatory
  merely because the application uses an agent SDK.
- NC-008: Codex app-server must not be required for ordinary CI or background
  automation when the Codex SDK supplies the needed coding-thread interface.
- NC-009: LangGraph, Temporal, or another orchestration runtime must not be
  placed downstream of an agent as though agentic autonomy were a prerequisite
  for graph or durability semantics.

#### Validation Method

Run skill-structure, Markdown, traceability, changed-scope review, security
review, and static trigger-evaluation checks over `design`, `ai-agent-design`,
`ai-stack`, the root catalog, project specs, and changelog. Recheck
version-sensitive selected-SDK, provider-adapter and interoperability
claims against current official documentation.

#### Test Method

Use should-trigger and quality scenarios for deterministic code, low-level and
typed direct calls, known multi-step workflows, dynamic tool choice,
provider-specific features, explicit framework override decisions, policy-owned
routing, replay-safe fallback, authenticated resume and cancel races, durable
approvals, bounded SDK specialists, and a Codex engineering specialist.
Confirm each follows the ownership chain, selects the lowest sufficient level,
and preserves the application-owned state, policy, and tool boundaries.

#### Evaluation Method

Review a representative multi-provider application containing deterministic
logic, general AI work, side-effecting tools, and specialist agents. Confirm
OpenAI Agents SDK is preferred for agentic behavior without becoming a
mandatory provider or distributed platform, explicit overrides remain valid, and every selected runtime
or component has a requirement, evidence state, owner, acceptance gate, and
revisit trigger.

<!-- /REQUIREMENT: REQ-019 -->

<!-- REQUIREMENT: REQ-020 status=superseded priority=P0 type=feature -->
### REQ-020: Report concise Implement lane progress from machine evidence

#### User Story

Implement users need one short, human-readable view of the persistent
lane, current or latest run, temporary workers, promoted work, remaining work,
and next public action without exposing changed files or disturbing execution.

#### Acceptance Criteria

- AC-001: Successful `run` completion seals a versioned `run-summary-v1` with
  task/correction/wave and temporary-resource totals, combined validation and
  review, lane promotion/release, source observation, queued-prompt status, and
  a structured next action. Its immutable finalization contract is unchanged.
- AC-002: Internal `lane-report` returns hard-cut
  `implement/lane-report-v2` with current or latest run progress,
  persistent-lane generation totals, a bounded current step, remaining steps,
  and one structured next public action.
- AC-003: Current-run task totals come from coordinator-v7 wave indexes. A task
  is promoted only when its owning wave records a valid `promoted_head`;
  committed or merged work remains in progress until that boundary.
- AC-004: Temporary-worker totals describe logical worker assignments from
  task-plane-v5. The report distinguishes planned, created, queued, active,
  finished, failed, and superseded assignments without inferring process
  liveness or enumerating worktree paths.
- AC-005: Wave totals, active-wave identity, and promotion progress come from
  validated wave-v4 and coordinator-v7 state. Released, integrated, pending,
  active, and finalization-pending generation totals remain a separate lane
  backlog rather than an aggregate of incomplete historical run evidence.
- AC-006: The source head is recorded before workers start and completion says
  only `unchanged`, `moved`, or `unknown_legacy`. Movement warns that public
  integration rebuilds and revalidates its candidate.
- AC-007: Summary bytes are prepared and digest-bound before generation
  release, sealed unchanged after release, projected to the handoff before
  queue activation, and returned exactly by `ALREADY_COMPLETE`. Interrupted
  finalization is idempotent and blocks another generation until complete.
- AC-008: Clean source and lane state reports the exact primary-project
  `$implement integrate "<primary-project-path>"` command. A dirty
  primary first directs the user to invoke `$commit` there.
- AC-009: The generated workspace labels its unchanged lane path
  `CODE — MANAGED PERSISTENT LANE` and supplies one manual
  `Implement: Show Lane Status` task. It renders concise human text by
  default, retains explicit JSON for machine callers, and uses a cleared
  dedicated terminal without echoing the invocation or stealing focus.
- AC-010: Generated workspace preflight classifies current, the exact previous
  four-task generated shape, or tampered. Init/run migrate only that exact
  previous shape; reuse is non-mutating and requests upgrade; tampering fails
  before mutation.
- AC-011: Reporting takes two complete bounded observations and emits only a
  matching validated snapshot. One retry is allowed; continued movement
  returns `WORKSPACE_BUSY` without partial counts, a lock-file write, or
  blocking the Implement writer.
- AC-012: Before coordinator-v7 exists, the report says planning is in progress
  and totals are unavailable. When no run is active it uses only the latest
  sealed pending summary, and legacy-only history remains explicitly
  unavailable rather than reconstructed.
- AC-013: Human and JSON lane reports contain no changed-file information,
  file paths, comparison statistics, commits, branch names, prompt content,
  private identities, or embedded run summaries, and their size is bounded.
- AC-014: The public Implement interface remains exactly five actions;
  hooks and the Worktree mutation API are unchanged, and `lane-report` receives
  no coordinator privilege.

#### Negative Criteria

- NC-001: Lane reports must not expose or compute raw diffs, changed-file
  totals, changed paths, prompt bodies, private run/lane IDs, private state
  paths, recovery artifacts, or reconstructed historical summaries.
- NC-002: Reporting must not ensure, refresh, checkpoint, integrate, chmod,
  create or acquire a writable lock, inspect lease resources through a writer,
  create an overlay, dirty a checkout, or otherwise mutate lane, source, Git,
  prompt, run, Worktree, lease, or hook state.
- NC-003: A forged helper/Python path, extra folder/task, changed argument, or
  released-but-unsealed summary must not be accepted as current or permit a new
  generation.
- NC-004: Worker counts must not claim operating-system process liveness or
  physical worktree presence, and committed or merged tasks must not be shown
  as promoted.

#### Validation Method

Run reporting, workspace, wave, resume, interoperability, Worktree, lifecycle
hook, contract, lint, skill-alignment, and changed-surface alignment checks in
disposable repositories and isolated Codex homes.

#### Test Method

Cover planning without a coordinator, every task and wave state, worker arm
and start distinctions, blocked and superseded tasks, promotion and cleanup,
every finalization phase, legacy-only pending history, source integration,
lane removal, exact prior-shape migration, stale Python, forged helpers,
arbitrary tampering, moving snapshots, output bounds, and zero-mutation
fingerprints across private state, Git, Worktree, leases, and lock metadata.

#### Evaluation Method

Complete and replay a disposable multi-wave run. Confirm the human report
shows promoted and remaining progress without file information, the JSON view
matches the same counts, committed work remains unpromoted, an unstable read
fails without interference, and public integration or removal changes only the
expected generation and next-action projection.

<!-- /REQUIREMENT: REQ-020 -->

<!-- REQUIREMENT: REQ-021 status=active priority=P0 type=feature -->
### REQ-021: Align skills with lean authoring and target-specific evaluations

#### User Story

Skill authors need `align-skill` to make each selected skill concise,
well-scoped, safely executable, and independently evaluable without imposing a
costly migration or runtime benchmark on the entire skill catalog.

#### Acceptance Criteria

- AC-001: Every authorized writable skill that completes alignment has one
  canonical `evals/trigger-prompts.csv` containing at least three realistic
  should-trigger prompts and three meaningful near-miss should-not-trigger
  prompts with unique non-empty IDs and prompts.
- AC-002: The structural validator accepts an independent `--require-evals`
  flag. Default validation permits legacy skills without evaluations while
  validating any canonical trigger CSV that exists; strict validation requires
  the canonical CSV for every selected skill.
- AC-003: Strict validation rejects missing or dual trigger authorities,
  malformed headers or boolean labels, blank fields, duplicates, and
  insufficient positive or negative cases without adding a legacy
  compatibility path.
- AC-004: Alignment reviews descriptions for a concise job and outcome,
  triggering intent, routing-relevant inputs or modes, and adjacent negative
  boundaries without requiring literal checklist words in always-loaded
  metadata.
- AC-005: Alignment keeps `SKILL.md` directive-first and focused on trigger,
  scope, workflow, guardrails, validation, and output. It moves deep domain or
  workflow guidance into focused one-level references, preserves rationale that
  affects decisions or safety, and treats more than 500 lines as a review
  warning rather than an automatic failure.
- AC-006: Each workflow block uses the least prescriptive safe form: goals and
  constraints when variation is safe, bounded defaults when a preferred route
  allows judgment, and tested scripts or exact sequences for fragile,
  repetitive, or deterministic behavior.
- AC-007: Material workflow or output changes receive realistic output-quality
  cases with expected results and concrete assertions, or deterministic tests
  when the intended outcome is fully machine-verifiable. Description-only or
  invocation-only changes require trigger coverage but not an artificial
  output benchmark.
- AC-008: Alignment reports static definition validation, fresh-runtime trigger
  observations, and output-quality comparisons as separate evidence lanes with
  explicit pass, fail, not-run, or unavailable states. Static prompt files are
  never represented as executed runtime evidence.
- AC-009: Report-only, remote, or unauthorized targets remain unchanged and are
  reported as partial or missing evaluation coverage rather than fully aligned.
- AC-010: Changes to skill guidance are checked against current official
  product documentation, focused validator tests, review, security, lint, and
  changed-surface alignment without installing the complete dirty source tree.
- AC-011: When `SKILL.md` exceeds 500 lines or is structurally overloaded,
  alignment classifies each instruction block by runtime ownership, preserves
  decision-changing and safety-critical content before moving or removing it,
  and either refactors by progressive disclosure or records a specific
  justified exception.
- AC-012: Long-skill review always records before-and-after logical line counts
  with the validator-compatible `splitlines()` method and records comparable
  token cost only when a compatible tokenizer or runner exposes it. Missing
  token evidence is reported as unavailable and never replaced by a mandatory
  dependency or approximate failure threshold.
- AC-013: Length alone never causes a skill split. Independently triggered jobs
  with distinct outcomes are routed toward separate skills, and initial new
  skill scaffolding remains owned by `skill-creator`.
- AC-014: Working-byte baselines use owner-only task storage and are removed by
  exact scoped cleanup after comparison, or retained only with a documented
  reason, permissions, cleanup owner, and deadline.
- AC-015: The canonical trigger CSV is a target-owned regular file. Validation
  rejects symlinks in its skill-relative path and any resolved path outside the
  skill before reading content, and malformed-case diagnostics identify rows
  without echoing IDs or prompts into logs.

- AC-016: Native quality comparisons select a model explicitly, freeze complete
  candidate/baseline/fixture and optional sibling-catalog inputs, and run bounded
  alternating repetitions. Retain exact case identity, byte/mode fingerprints,
  outcomes and bounded redacted provenance-bound evidence for independent review.
- AC-017: Require complete native evidence and both anonymous assertion grades;
  deterministic safety checks cannot be waived by a judge. Separate agent/judge
  elapsed time and usage; unknown descendant accounting, cache comparability,
  native Plan Mode and tool schemas remain explicit qualification limitations.

#### Negative Criteria

- NC-001: Basic catalog validation must not require immediate evaluation
  migration for every existing skill.
- NC-002: Alignment must not add empty evaluation boilerplate, brittle semantic
  regex checks, a hard 500-line limit, or duplicate Markdown and CSV trigger
  authorities.
- NC-003: A missing live runner or baseline must remain visibly unverified and
  must not be converted into a runtime or quality pass.
- NC-004: Removing passive prose must not discard decision-changing rationale,
  safety constraints, domain knowledge, or validation requirements.
- NC-005: Alignment must not mechanically summarize every section, move
  always-needed guardrails behind conditional reads, split a skill only to
  satisfy a size target, or treat unavailable token evidence as a failure.
- NC-006: Alignment must not use a line-count method that disagrees with the
  validator, leave temporary working-byte snapshots behind silently, or send
  private target content to an external tokenizer or runner without
  authorization.
- NC-007: Validation must not follow an eval path outside the selected skill or
  disclose raw trigger IDs or prompts in failure output.

#### Validation Method

Run the validator self-test, strict validation of `align-skill`, default
validation of the source catalog, portable upstream validation, Python and
Markdown checks, focused code and security review, project-spec validation,
and final changed-surface alignment.

#### Test Method

Cover strict and default modes; valid and missing evaluations; malformed CSV
headers, labels, blanks, duplicates, and case counts; Markdown-only and dual
trigger authorities; external file and directory symlinks; redacted duplicate
diagnostics; 500/501-line warning behavior; stateful-profile composition;
semantic 700-line refactoring and justified-exception cases; and the unchanged
real-source catalog regression.

#### Evaluation Method

Review `align-skill` against positive prompts for existing-skill alignment and
near-miss prompts that belong to new scaffolding, whole-project alignment, or
ordinary implementation. Compare material output changes against the captured
pre-edit skill snapshot when a clean evaluation runner is available, and
report unavailable runtime or compatible token evidence separately from static
readiness. Include a mixed 700-line target and a safety-critical target whose
justified core remains over the soft budget.

<!-- /REQUIREMENT: REQ-021 -->

<!-- REQUIREMENT: REQ-022 status=active priority=P0 type=feature -->
### REQ-022: Keep commit-push Git effects workflow-owned

#### User Story

Skill users need an explicitly authorized `commit-push` workflow to inspect its
fixed remote and publish the current branch without depending on project
lifecycle classification or weakening publication safety.

#### Acceptance Criteria

- AC-001: `commit-push` validates the exact read-only Git query shapes it uses,
  including version, remote URL, symbolic-ref, remote-ref listing, show-ref,
  and rev-list, without treating a lifecycle hook as their authority.
- AC-002: One exact fetch from `origin` for the literal current branch may
  update only its matching remote-tracking ref and object database while
  suppressing `FETCH_HEAD`, tags, automatic maintenance, and commit-graph
  writes. The publication workflow rejects an active reference-transaction
  hook that could introduce hidden project effects.
- AC-003: One exact non-force push from `HEAD` to the same literal current
  branch on `origin`, optionally setting that branch's upstream, is admitted
  only when no active pre-push or reference-transaction hook can introduce
  hidden project effects.
- AC-004: A dirty `commit-push` workflow obtains its local commit through the
  existing claim-bound whole-repository commit transaction. A semantically
  explicit user action binds one task grant before preparation. Corrected
  no-commit attempts may retry under that grant; a successful local commit
  consumes its one-commit allowance while publication may still retry. This
  never admits raw `git add` or `git commit`.
- AC-005: Force, delete, mirror, all, tags, wildcard, arbitrary-remote,
  arbitrary-refspec, URL-targeted, dynamic, composed, hook-bearing, or otherwise
  ambiguous fetch and push commands remain denied by the publication workflow
  and any independent repository policy.
- AC-006: Source tests prove the recognized and rejected command matrix without
  contacting a remote or mutating the developer checkout. Project lifecycle
  hooks remain neutral. Installed parity, hook trust, restart, fresh-session
  behavior, and a real push remain separate rollout gates.
- AC-007: The relevant fetch or push URL for `origin` resolves to exactly one
  HTTPS, SSH, or scp-style network target with a strictly validated authority.
  Local paths, file or external-helper transports, option-like authorities,
  embedded whitespace, and multiple URLs remain ambiguous.

#### Negative Criteria

- NC-001: Do not generalize the workflow to arbitrary `git fetch`, `git push`,
  `git config`, `git remote`, or `git symbolic-ref` shapes.
- NC-002: Do not infer safety only from an external working directory, because
  Git effects are rooted in repository metadata and remote refs rather than the
  process cwd.
- NC-003: Do not bypass repository-owned publication, Worktree, Task
  Implementer, Agentic SDLC, credential, or remote-policy controls.
- NC-004: Do not run a live push as part of source-level regression testing.

#### Validation Method

Run focused commit authorization and publication tests, a neutral project-spec
hook regression, disposable-repository Git-effect tests, Python and Markdown
checks, project-spec validation, security and code review, changed-surface
alignment, and repository hygiene checks.

#### Test Method

Cover every admitted read query, constrained current-branch fetch, push with
and without upstream setup, missing or active pre-push and
reference-transaction hooks, detached head, branch mismatch, alternate remotes,
unsafe or multiple URLs, unsafe flags, multiple or wildcard refspecs, command
composition, and raw Git mutations.

#### Evaluation Method

Reproduce the publication workflow's accepted and rejected commands in a
disposable repository while the project-spec hook remains neutral. After
separately authorized installation and restart, repeat the same preflight in a
fresh session before any separately authorized real publication.

<!-- /REQUIREMENT: REQ-022 -->

<!-- REQUIREMENT: REQ-023 status=active priority=P1 type=feature -->
### REQ-023: Design governed production AI agent subsystems

#### User Story

Agent builders need a provider-neutral skill that turns workload goals and
risk constraints into a complete agent-subsystem design without duplicating
AI stack selection or implying implementation authority.

#### Acceptance Criteria

- AC-001: The repository provides an implicitly invokable, advisory
  `ai-agent-design` skill with a design-request interface and report-only help, and no
  repository, installation, deployment, credential, or live-system authority.
- AC-002: The skill classifies each AI-enabled capability as deterministic
  code, a direct model call, a deterministic workflow containing model calls,
  or an agent before selecting a topology. It prefers the least-agentic
  sufficient design and a bounded single agent before multi-agent patterns. A
  direct call is one bounded application-level inference operation; bounded
  transport retries or schema-repair retries do not change that class while
  the application still owns continuation and no tools or effects are added.
- AC-003: The skill owns agent-specific patterns, policies, contracts, and
  synthesis for the complete agent subsystem. When active inside a `design`
  workflow, it receives one explicit delegation and does not route back. It
  passes a frozen workload and policy contract to `ai-stack` for component and
  technology selection when at least one model-backed capability remains, then
  incorporates that scoped decision without restating its vendor selection
  corpus or reopening classification. A deterministic-only result takes
  precedence even when the request initially asked for AI-stack review: it
  records that no AI component is required and skips technology selection.
  When a direct `ai-stack` request delegates a disputed provisional contract,
  the skill returns only the frozen contract and skips a nested stack handoff
  so component selection executes exactly once.
- AC-004: For agent-classified capabilities, the design workflow requires an
  explicit provider-neutral reference architecture that separates product
  identity, trusted control and policy, model-directed execution, durable
  session state, context and governed memory, capability tools, and
  observability behind versioned interfaces. Simpler behavior classes reject
  unneeded runtime or session layers. Every applicable design also covers task
  and agent contracts, deterministic authorization and approvals, state and
  durability, idempotent effects, failure recovery, security, evaluation,
  governance, rollout, and rollback. Before dispatching an effect-capable
  action, trusted state persists its authorized immutable intent and
  idempotency identity; the receipt and independent verification follow
  dispatch so resume can reconcile the crash boundary without blind replay.
- AC-005: The skill routes surrounding whole-product design to `design` and
  `app-stack`, focused technology due diligence to `research`, and checklist
  review of an existing architecture to `system-design-rules`.
- AC-006: `SKILL.md` remains lean and directive-first. Detailed reusable
  guidance is split into focused references for classification and patterns;
  runtime architecture and sessions; contracts, context, and memory; tools,
  authority, and security; durability, failures, and effects; and evaluation,
  observability, and governance; a conditional resource-safety reference covers
  runtime pressure and delegated admission.
- AC-007: The output contract includes a capability map that explicitly lists
  deterministic code, direct model calls, deterministic AI workflows, and
  agents even when a class is empty; topology; the reference architecture and
  provider-neutral interfaces; a bounded agent loop and durable session
  contract when present; ownership and policy decisions; operator progress,
  steer, cancel, and escalation controls; independent outcome verification;
  the `ai-stack` component table when an AI component remains, or an explicit
  `Skipped - no AI component required` decision for deterministic-only scope;
  failure and recovery design; evaluation and operations; rejected
  alternatives; switch conditions; and a logical-only implementation handoff.
- AC-008: Canonical trigger evaluations cover positive agent-design requests
  and near misses owned by adjacent skills. Process and quality evaluations
  include a direct-call lower bound, a deterministic approval-aware support
  workflow, a deterministic-code lower bound, an evidence-disciplined bounded
  diagnostic agent, a durable orchestrator-worker design, a controlled effect
  with ambiguous-delivery recovery, governed memory curation with rollback,
  and an originating `ai-stack` handoff that returns the frozen contract
  without a nested stack selection.

- AC-009: Applicable designs bound intermediate capture/allocation, measure the
  actual resource scope during long tools and streams, reserve cleanup capacity,
  and define pressure/unknown-visibility behavior. Delegation uses bounded
  lifetime graph growth and disjoint child budgets that cannot reset on replan.
- AC-010: Hidden SDK helpers have semantic operation identities independent of
  transport retries. Parent settlement closes submission and proves descendant
  quiescence. Cleanup remains narrowly scoped after task expiry; action approval,
  access provisioning and evidence disclosure are separate purposes.
- AC-011: Restored context cannot revive revoked inputs; current-denial barriers
  reconcile before serving. Cross-owner evidence retains immutable dependencies
  and does not imply one atomic global snapshot. These rules remain generic and
  provider-neutral; ai-stack owns framework preference and provider selection.

#### Negative Criteria

- NC-001: The skill must not make provider-specific frameworks, MCP,
  multi-agent topology, long-term memory, a workflow engine, or new
  infrastructure mandatory without a current requirement and owner.
- NC-002: Model instructions or model-based guardrails must not become the
  authorization boundary for tools, tenant data, approvals, or side effects.
- NC-003: The skill must not implement the design, assign repository paths,
  install dependencies, provision services, perform paid calls, or mutate live
  systems.
- NC-004: The source must not copy private paths, confidential material,
  customer data, secrets, or volatile vendor claims into reusable guidance.

#### Validation Method

Run strict target skill validation, JSON and Markdown checks, source catalog
validation, focused skill alignment, code and security review, changed-surface
alignment, project-spec validation, and repository hygiene checks.

#### Test Method

Exercise balanced should-trigger and near-miss prompts, all four behavior
classes, single-agent and multi-agent topology decisions, `ai-stack` handoff
completeness, control/execution/session boundaries, durable checkpoints and
operator control, authenticated and authorized high-risk approval boundaries,
credential and sandbox isolation, duplicate delivery and ambiguous effects,
the crash boundary after dispatch but before receipt persistence, governed
memory promotion and rollback, independent outcome verification, the
originating `ai-stack` non-recursive return path, and output-contract coverage.

#### Evaluation Method

Compare representative skill-assisted designs against a no-skill baseline.
Report static validation, installed parity, fresh-session routing, and output
quality as separate evidence states.

<!-- /REQUIREMENT: REQ-023 -->

<!-- REQUIREMENT: REQ-024 status=active priority=P0 type=constraint -->
### REQ-024: Keep historical lifecycle phase state fully advisory

#### User Story

Codex users need ordinary work, Implement runs, and Agentic SDLC runs
to remain independent from retired private lifecycle phases, seals, waivers,
and project-instruction reload state without weakening canonical project-spec
maintenance or workflow-owned safety.

#### Acceptance Criteria

- AC-001: Project lifecycle hooks may inspect, reconcile, maintain, and report
  project contract state, but they never deny a tool call, request a Stop
  continuation, return `continue: false`, or make session completion depend on
  lifecycle state.
- AC-002: Missing historical state, every former lifecycle phase, stale or missing
  receipts, render failures, ownership conflicts, lock contention, maintenance
  failures, and reload recommendations produce only bounded, redacted advisory
  diagnostics.
- AC-003: Implement planning, dispatch, integration, promotion,
  cleanup, resume, and finalization depend only on Implement-owned
  prompt, plan, task, claim, worktree, evidence, Git, and recovery state.
  Accepted root intent and the canonical v2 project-spec receipt are required
  before spec-dependent planning and dispatch; historical lifecycle phase,
  waiver, project-instruction state, and terminal seal evidence are optional
  observations.
- AC-004: Agentic SDLC phase progression, implementation, validation,
  evaluation, commit, promotion, and completion depend only on SDLC-owned
  intent, artifact, plan, evidence, authorization, Git, retry, and recovery
  state after canonical project-spec reconciliation. The canonical v2 receipt
  is required before spec-dependent planning and dispatch; historical
  lifecycle phase and project-instruction mutation remain advisory side lanes
  rather than mandatory phases.
- AC-005: Prompt-impact and material-change decisions remain authoritative
  workflow checks, but bind to accepted prompt revisions, semantic contract
  inputs, the canonical spec pair, and locked plans instead of historical
  lifecycle receipts.
- AC-006: Implement and Agentic SDLC never apply project instructions
  automatically or stop for `reload_required`. They may report a recommended
  change; explicit project-instruction mutation remains a separately invoked
  operation with its own filesystem, ownership, and recovery safety.
- AC-007: Existing authoritative workflow records remain readable without a
  compatibility execution path. Retired lifecycle-only adjunct files and
  fields are ignored rather than migrated into workflow identity; invalid
  workflow-owned evidence remains owned by that workflow's recovery policy.
- AC-008: Existing loaded repository instructions remain authoritative for the
  active session. A future instruction change does not stop or invalidate the
  current workflow solely because a fresh session would load different bytes.
- AC-009: An explicit ordinary `$commit` never requires a lifecycle seal,
  waiver, receipt, phase, or sibling attestation. Its current-turn
  authorization, repository instructions, Git and branch checks, secret review,
  Worktree ownership, and workflow-owned commit policy remain authoritative.

#### Negative Criteria

- NC-001: Advisory lifecycle conversion must not weaken Implement or
  SDLC authorization, secret handling, destructive-action approval, worker
  ownership, test and review evidence, exact-SHA promotion, retry budget, or
  recovery invariants.
- NC-002: Private historical lifecycle state must not become a caller-authored authority.
  Unsafe private maintenance or explicit project-instruction mutation fails
  within that helper while the enclosing requested workflow continues.
- NC-003: Enforcement-only lifecycle commands, phases, and receipts must not
  remain as undocumented no-op compatibility shims or alternate execution
  paths.
- NC-004: Advisory diagnostics must not include prompts, transcripts, secrets,
  customer data, private endpoints, repository contents, or absolute private
  state paths.

#### Validation Method

Run hook, Implement, Agentic SDLC, project-instruction, maintenance,
skill-structure, Markdown, code-review, and security checks. Report source,
installed parity, fresh-session activation, and disposable workflow completion
as separate evidence states.

#### Test Method

Exercise every former lifecycle phase and failure class in ordinary, Task
Implementer, and SDLC contexts and prove progression continues. Pair each case
with a workflow-owned negative control that must still stop.

#### Evaluation Method

Run disposable Implement and SDLC workflows with historical lifecycle
support absent or faulted, then repeat with one canonical-spec or
workflow-owned safety failure. The historical-state failure must not gate the
run, while the negative control must remain blocked.

<!-- /REQUIREMENT: REQ-024 -->

<!-- REQUIREMENT: REQ-025 status=active priority=P0 type=feature -->
### REQ-025: Maintain one project contract across every agent workflow

#### User Story

Codex users need every direct root-user prompt to be classified consistently so
durable project requirements and their designs remain current across ordinary
sessions, Implement, Agentic SDLC, and delegated worker execution.

#### Acceptance Criteria

- AC-001: Every real direct root-user prompt receives one best-effort,
  statement-level classification attempt. Durable changes to product behavior,
  constraints, acceptance, design, or implementation enter the project
  lifecycle; questions, status requests, conversation, and unrelated operations
  do not.
- AC-002: `maintain-project-specs` is the only schema, parser, renderer,
  traceability, migration, and paired-publication owner. The normal path accepts
  only schema v2, while explicit migration converts recognized v1 ownership.
- AC-003: A durable requirement and its design shell are reconciled before
  implementation. After implementation, the same design records implementation
  evidence and independently checked verification evidence through separate
  design-readiness and delivery statuses.
- AC-004: Scope defaults to the session startup directory, an explicit project
  path takes precedence, and ambiguous cross-project scope requires user
  clarification. Each selected project owns its own `docs/requirements.md` and
  `docs/design.md` pair.
- AC-005: UserPromptSubmit intake persists metadata and digests only, excludes
  secret-bearing, system, compaction, continuation, and subagent prompts, and
  never stores raw prompt bodies. Concurrent delivery of one session/turn is
  serialized and publishes one idempotent intake record.
- AC-006: Hooks never deny tool calls, participate in Stop, or make session or
  workflow completion depend on project-spec state. SessionStart observes the
  actual canonical documents, and missing historical lifecycle state never
  produces `ADVISORY_UNAVAILABLE`.
- AC-007: Implement and Agentic SDLC use the canonical owner rather than
  independent parsers or schemas. Root agents classify and publish; workers
  inherit one root intent and return typed `spec_gaps` proposals without
  writing project specs. Worker path inventories preserve both sides of a
  rename, and gap text is sensitive-screened before output or persistence.
- AC-008: Paired publication binds Git HEAD and both prior document digests,
  validates the complete candidate pair, serializes writers, journals metadata,
  holds verified no-follow project/docs directory descriptors, rechecks Git and
  both file states at each replacement boundary, and rolls back only unchanged
  candidate bytes if a later publication step fails. Canonical pair inspection
  uses the matching shared lock and observes a complete pair.
- AC-009: Focused source tests prove classification injection, secret and worker
  exclusions, v1 rejection and migration, traceability, delivery evidence,
  concurrent intake, compare-and-swap race handling and rollback, directory
  redirection rejection, worker rename and sensitive-gap rejection, Task/SDLC
  adapter use, and safe installer retirement of obsolete project-spec hook
  registrations. Installed parity and fresh-session activation remain separate
  verification lanes.

- AC-010: Owner templates and newly emitted managed regions keep metadata
  compatible with default Markdown line-length validation. Each exception applies to
  the indivisible machine-readable marker line; prose remains checked. Preserve
  marker syntax, semantic records, human-owned envelopes, and paired-write guards.

#### Negative Criteria

- NC-001: A model classification, hook observation, worker proposal, or stale
  private record must not independently authorize paths, requirement removal,
  delivery completion, or verified status.
- NC-002: The system must not retain a second normal parser, alternate schema,
  lifecycle state machine, PreToolUse/PostToolUse project-spec observer, or
  project-spec Stop delegate as a compatibility path.
- NC-003: Best-effort intake must not be described as guaranteed durable
  persistence when a session is interrupted before the root agent publishes the
  canonical pair.

#### Validation Method

Run canonical parser, migration, transaction, hook, Implement, Agentic
SDLC, installer, skill-contract, Markdown, and changed-surface alignment checks.

#### Test Method

Exercise direct ordinary, Implement, Agentic SDLC, worker, secret,
continuation, ambiguity, concurrent writer, partial publication, v1 migration,
pending design, implemented design, and independently verified design cases.
Inject Git-head drift, external document writes, a swapped `docs` symlink, a
reader during split-write recovery, protected-path renames, and secret-bearing
typed gaps.

#### Evaluation Method

Compare source validation, disposable installed parity, fresh-session hook
activation, and representative end-to-end workflow completion as independent
evidence lanes without inferring one from another.

<!-- /REQUIREMENT: REQ-025 -->

<!-- REQUIREMENT: REQ-026 status=superseded priority=P1 type=feature -->
### REQ-026: Explain branch-aware Implement lane removal in help

#### User Story

Implement users need report-only help to explain how to select an old
persistent lane for removal after the primary checkout has moved to another
branch, without exposing a real user's local paths or adding another public
workflow control.

#### Acceptance Criteria

- AC-001: `$implement --help` and `$implement -h` remain concise,
  report-only, and limited to the existing five public actions and documented
  positional arguments.
- AC-002: Help explains that when the primary checkout is on a different branch
  from the lane's recorded source branch, omitting `[project-folder]` from that
  primary checkout can resolve a different workspace.
- AC-003: Help shows one public-safe illustrative command that passes the
  project directory inside the existing lane to `workspace remove`, using only
  generic angle-bracketed placeholders for the username, repository, lane, and
  project.
- AC-004: `[project-folder]` remains the only public selector. The guidance adds
  no action, flag, alias, internal transition, or requirement to expose a real
  branch, worktree ID, private-state path, or environment-specific identity.
- AC-005: The example does not weaken removal safety: the command still removes
  only an idle, clean, fully integrated lane after exact reachability and
  identity validation.

#### Negative Criteria

- NC-001: Help must not advise switching the Implement lane itself to
  another branch or imply that arbitrary worktrees can be removed.
- NC-002: Help must not contain an observed username, repository path, lane
  identity, prompt content, or private workflow state.
- NC-003: A help request must not inspect project state, invoke removal, or
  authorize any other workflow mutation.

#### Validation Method

Run the Implement contract smoke test, strict stateful skill validation,
Markdown checks, changed-scope review and security lanes, canonical spec
validation, and final alignment.

#### Test Method

Assert that the skill, README, and workflow cases describe the branch-aware
fallback, retain exactly five public actions, use the public `[project-folder]`
argument, include the generic placeholder example, and keep help side-effect
free.

#### Evaluation Method

In a separately installed fresh session, request Implement help and
verify that it explains the fallback without inspecting the repository or
revealing environment-specific paths. Keep that runtime observation separate
from source validation.

<!-- /REQUIREMENT: REQ-026 -->
<!-- REQUIREMENT: REQ-027 status=active priority=P1 type=feature -->
### REQ-027: Reuse a complete, accessible digital-textbook course standard

#### User Story

Course authors need the source-owned `create-learning-course` skill to combine
the established course conventions with authoritative instructional-design
guidance and apply them to new subjects without inheriting one domain's stack.

#### Acceptance Criteria

- AC-001: Explicit invocation produces definition-first, prerequisite-ordered
  lessons with observable outcomes, worked examples, scaffolded practice,
  feedback, review and a transfer assessment; revisions preserve useful depth.
- AC-002: The default publication is complete, self-contained HTML with the
  established light palette, wide responsive layout, persistent desktop TOC,
  contextual accessible SVGs and a title-and-guided-hours-only banner.
- AC-003: Practical guides use one seven-section structure, explain purpose
  and architecture, and agree with lab identity, actual commands and outputs.
- AC-004: Reusable templates, format rules and checks cover prose/source
  parity, links, accessible figures, safety and separate evidence lanes.
- AC-005: Subject, programming language, toolchain, target infrastructure and
  numerical/performance acceptance are explicit course-profile choices.
- AC-006: Research informs the skill through public authoritative references;
  source, installed skill, fresh routing and output-quality evidence remain
  distinct. The source update does not install or publish the skill.

- AC-007: Give each lesson a descriptive numbered title and one short,
  actionable Objective with its key concept emphasized. Match the title,
  objective and emphasis in the syllabus. Follow the objective with ordered
  links to one or more named topics. Teach each concept under its own heading
  before its Quiz, collapsed worked answer and visible Tips.
- AC-008: Explain unfamiliar terminology at first use and match depth to prior
  knowledge. Keep simple concepts brief. Trace difficult mechanisms through
  concrete reasoning, assumptions and limitations. Use original accessible
  diagrams only when they clarify the topic. A prose-only lesson is valid.

- AC-009: Permitted full-course browser verification defaults to owned headless
  Playwright Test with Chrome and isolated state. Retain desktop, 390px and
  320px rendering, keyboard, zoom/reflow, mobile TOC, local scroller and diagram
  checks, artifact/browser identity, assertions, screenshots/traces and cleanup
  evidence. Optional isolated headless MCP exploration is a separate lane.
- AC-010: Screen unlock, monitor selection and foreground windows are not web
  verification prerequisites. Unavailable or denied browser execution leaves
  required evidence pending while permitted authoring may continue; review-only
  and lesson-only requests do not gain implicit browser work.

- AC-011: Every complete course has exactly one independent course-wide Glossary.
  Include taught key terms and abbreviations with concise definitions and full
  expansions where applicable, sorted A–Z by displayed key ignoring case.
  Consolidate repeated entries while preserving distinct meanings. Lessons and
  supporting guides contain no local glossary sections; optional lesson References
  follow the last topic and remain last. Preserve first-use explanations.
  A lesson-only revision updates the owning course glossary where available
  without creating an unrequested full course or a duplicate glossary.

- AC-012: Every complete course has exactly one independent Where to Go Next
  section, shared by all lessons and supporting guides, followed by the single
  Glossary and final Official references. Give concrete optional onward learning
  steps tied to completed course competencies, one option per bullet. Do not
  create lesson-local next-step sections or add unrequested prerequisites,
  installations, runtime dependencies or completion gates. A lesson-only revision
  updates the owning course section where available without creating an
  unrequested course package; a standalone lesson keeps onward guidance in
  its handoff rather than adding either course appendix inside the lesson.

- AC-013: Use one shared typography and semantic heading hierarchy across courses.
  Official references use numbered lists; every Where to Go Next separates
  options into bullets. Glossary is one independent section shared by all lessons
  and supporting guides. Do not render Syllabus or Course mission sections or
  navigation entries; retain planning sources and move unique audience,
  prerequisites, readiness, outcomes and safety context into the orientation
  or owning teaching before removing those presentation sections.

- AC-014: Distinguish self-contained reading from linked companion downloads and separately delivered runtime sources; avoid redundant lab kits. Explicitly declared local links remain bounded by a publication root.
- AC-015: Supply a generic executable build scaffold with directory-independent build/check wrapper, course-owned renderer adapter, deterministic explicit-inventory ZIPs, path validation, configured exact-byte budgets and atomic per-file outputs. No GPU assumptions, installed-skill runtime dependency or implicit dependency installation.

- AC-016: Each topic asks one practical question about its key decision or
  mechanism, offers an immediately available reasoned answer in an initially
  closed native disclosure and ends with concise, actionable advice. A topic
  with practical work links to the matching guide before the quiz. Keep one
  complete seven-part guide per activity in Practical work.
- AC-017: Verify subject accuracy against authoritative sources and review
  language separately across all learner text. Check topic navigation,
  feedback and diagram ownership in addition to overall course structure.
  Preserve distinct teaching and practical capabilities during revisions.

#### Negative Criteria

- NC-001: Do not ship learning histories, source-coverage tables, removed
  navigation clutter, displayed time formulas or research-review datelines.
- NC-002: Do not compress complete teaching into summaries, remove unique
  material during consolidation, or claim target execution from static checks.
- NC-003: Do not copy private material or force GPU/runtime machinery into
  unrelated courses; no backward-compatibility wrappers are required.
- NC-004: Browser defaults do not authorize dependency installation, external
  publication, live labs, personal-profile reuse or bypassing a denied action.
  Browser assertions and screenshots do not replace semantic visual review.

- NC-005: Do not accept the retired four-section lesson layout, require a
  diagram quota or substitute lab links for topic feedback. Updating the
  reusable skill leaves existing courses and installed copies unchanged.

#### Validation Method

Run strict skill validation, focused template tests, lint, link and privacy
review, and inspect alignment of prose, assets, metadata and evaluations.

#### Test Method

Use a portable starter and negative fixtures for navigation, source parity,
unsafe embeds and diagram accessibility; define technical, nontechnical and
revision output cases, including a read-only review boundary.

#### Evaluation Method

Compare the working-byte baseline and revised output in clean contexts when
available. Otherwise label runtime routing and comparative quality unavailable
without inferring them from static validation.

<!-- /REQUIREMENT: REQ-027 -->
<!-- REQUIREMENT: REQ-028 status=active priority=P1 type=feature -->
### REQ-028: Provide reusable Nebius infrastructure guidance and safe SDK assets

#### User Story

Cloud engineers need one portable Nebius skill covering compute, storage,
networking, observability, IAM, and API/SDK integration, with practical examples
and reliable inspection helpers reusable outside this monorepo.

#### Acceptance Criteria

- AC-001: Six domain routes lead to current official-source guidance, service maturity and availability checks, lifecycle, permissions, effects, readiness, and reusable assets. Soperator, Serverless AI, and MLflow have selection/integration coverage.
- AC-002: Python assets use one tested SDK contract for explicit identity, complete bounded pagination, typed failures, operation deadlines, owned client closure, and sanitized complete/incomplete reports.
- AC-003: Existing IAM group adoption, credential partial-success recovery, bucket mismatch detection, VPC pagination, and active diagnostic boundaries fail safely.
- AC-004: Existing VPC/quota and new compute/Kubernetes/storage inspectors work from an isolated skill copy; practical provisioning examples have offline tests and real SDK schema checks.
- AC-005: Source tests, SDK compatibility, installation portability, runtime triggers, output quality, and live cloud evidence are reported independently.

- AC-006: A scoped design-only consultation returns provider constraints,
  service options, integration prerequisites, owners, sources, assumptions and
  later validation needs without demanding credentials or executing preflight.
  Return to the active design owner without selecting its AI/application stack.

#### Negative Criteria

- NC-001: Do not modify or depend on donor service projects, copy private automation, invent a cloud orchestration CLI, or retain compatibility shims.
- NC-002: Do not treat skill selection as mutation authority, report failed inventory as empty, print secrets, silently substitute cloud targets, or run privileged diagnostics as passive observation.

#### Validation Method

Strict skill validation, canonical spec validation, focused lint/syntax and
reference checks, and an isolated-copy portability check.

#### Test Method

Offline unittest regression tests and separate real SDK import/request-schema
smoke checks against the pinned validation dependencies.

#### Evaluation Method

Review category coverage and public-safe references; define trigger and output
quality cases. Fresh model/runtime and live target proof are separate optional
lanes and cannot be inferred from deterministic checks.

<!-- /REQUIREMENT: REQ-028 -->
<!-- REQUIREMENT: REQ-029 status=satisfied priority=P1 type=feature -->
### REQ-029: Verify and bound explicit Nebius audit investigations

#### User Story

Cloud investigators need to identify the caller, establish effective tenant
Audit Logs read access, and investigate resource changes without silent actor
or region substitutions, sensitive output, or false completeness claims.

#### Acceptance Criteria

- AC-001: Every live query resolves the configured or explicit CLI profile and verifies the caller for the selected tenant before querying; the first validated audit page proves effective access and is retained.
- AC-002: Exactly one resource, explicit subject, current subject or tenant-wide selector is required. Region is explicit or verified from a project in the selected tenant; missing or failed discovery stops.
- AC-003: Authentication, permission denial, invalid responses, complete empty results and partial results are distinct. Requests, output, pagination and total time are bounded; continuation preserves the original absolute window.
- AC-004: Summary and JSON expose safe identity, scope, status, correlation and completeness. Names require explicit inclusion; raw payloads, credentials, stderr and sensitive filter literals are never printed.
- AC-005: Dry runs are entirely offline and identify unresolved inputs and unverified access. No compatibility aliases preserve removed flags or implicit selectors.

#### Negative Criteria

- NC-001: Never create credentials, repair authentication, enumerate or modify IAM grants, export logs, install the skill, or perform live validation implicitly.
- NC-002: Do not infer audit permission from whoami or dry-run success, substitute the current caller into unknown-actor investigations, or infer a human from a service-account actor alone.

#### Validation Method

Run focused helper, privacy, CLI/help, skill structure and evaluation checks,
canonical spec validation and changed-scope alignment.

#### Test Method

Use an isolated fake CLI for ordered identity/access calls, tenant selection,
negative permission controls, offline previews, malformed results, bounded
pagination and time/output failures. No cloud credentials or network required.

#### Evaluation Method

Review explicit-only routing and investigation cases. Keep offline source,
isolated-copy portability, installed runtime and live access proof separate.

<!-- /REQUIREMENT: REQ-029 -->
<!-- REQUIREMENT: REQ-030 status=active priority=P0 type=feature -->
### REQ-030: Distribute skills and hooks across Codex and Claude without losing behavior

#### User Story

Users need one in-place skill catalog installable through native Codex and
Claude plugins and the install-plugins lifecycle skill, with agent-neutral
alignment and independently verified runtime behavior.

#### Acceptance Criteria

- AC-001: Git-root Codex and Claude marketplace catalogs reference native manifests under skills; existing skill directories stay in place and explicit paths exclude fixtures.
- AC-002: Native plugin installation and legacy-copy migration follow REQ-104;
  native managers own all active hook registrations.
- AC-003: Preflight, source ownership, backups and idempotency preserve unrelated files and settings. Claude hook replacement changes only the hooks member of settings.json.
- AC-004: All classified hook owners preserve their declared native host identity, isolated state, tool effects and Stop arbitration through shared adapters. Missing identity never grants authority; Codex state paths and workflow semantics remain intact.
- AC-005: align-skill has a portable core and separate Codex/Claude checks, preserves optional host metadata and intentional product-specific capabilities, and provides common trigger and quality evaluation interfaces.
- AC-006: Public explicit-only and coordinator-only invocation boundaries survive packaging. Source, installed, fresh runtime and comparative quality evidence remain distinct.
- AC-007: Every source skill has host-neutral execution guidance and native Codex/Claude invocation, while product-specific configuration targets, protocol identifiers, public actions, resources, authorization, worker ownership, state and recovery remain intact. Shared workflow paths resolve through the selected host adapter; unsupported capabilities are explicit and never replaced by weaker behavior.
- AC-008: Catalog alignment records a working-byte behavior inventory for every skill, validates both host profiles and installation resource parity, and keeps Help, Learning Loop and target-owned trigger evals. Hook runtime reuse rejects unsafe writable paths or payloads on either host.

- AC-009: Codex and Claude installations are used independently. Within-agent worker, Commit and Worktree coordination remains supported; cross-agent concurrent execution, state transfer and handoff are outside this contract.
- AC-010: Shared runtime loading uses declared complete bundles, validates the loader and transitive support before execution, and rejects unsafe candidates without ambient import or partial-bundle fallback.
- AC-011: Configuration permission inspection executes reviewed source only with repair disabled; installed helper drift remains a failure. Hook parity requires independently successful regular-file reads and valid matching digests.

#### Negative Criteria

- NC-001: Do not duplicate or relocate the skill catalog, redirect CODEX_HOME into Claude, transfer active workflows between agents, or change worker/commit ownership and recovery gates.
- NC-002: Do not claim that skills-only npx installation registers hooks, or that packaging and static alignment prove native triggering or complete workflow behavior.
- NC-003: Do not install into a real user home or publish the marketplace as part of source alignment. The separately owned config-claude skill remains in scope for preservation, not personal configuration application.

- NC-004: Do not add legacy aliases, mixed-version runtime fallbacks, shared cross-agent locks or cross-agent workflow coordination.

#### Validation Method

Validate both native manifests and catalogs, host-aware skill contracts,
installer helper contracts, deterministic adapters and the canonical specification pair.

#### Test Method

Use isolated homes and fixture payloads for mode selection, ownership,
configuration preservation, native plugin loading, identity, tool and Stop
boundaries; preserve the existing Codex regression suites.

#### Evaluation Method

Run align-skill triggers and baseline quality comparisons in fresh Codex and
Claude contexts when safe authenticated runners are available. Report missing
runtime capabilities or credentials as unavailable, never as passing evidence.

<!-- /REQUIREMENT: REQ-030 -->
<!-- REQUIREMENT: REQ-031 status=active priority=P1 type=feature -->
### REQ-031: Reconcile a Claude-native personal configuration

#### User Story

Users need an explicitly invoked config-claude skill with the setup,
reconciliation, recovery and validation capabilities of config-codex, using
Claude-native files while preserving personal configuration and shared workflows.

#### Acceptance Criteria

- AC-001: One sibling skill works from Codex and Claude, targeting CLAUDE_CONFIG_DIR or the native default, with explicit-only invocation and inspection-free help.
- AC-002: Reconciliation preserves unrelated instructions and settings, patches only requested differences, backs up changed files only, and produces a no-write second run. Missing settings recover through exclusive private creation; malformed, unsafe or concurrently changed targets are rejected.
- AC-003: Native user roles restrict tools to Read, Grep and Glob and inherit models. Context hooks advertise validated role candidates subject to effective override checks; existing Codex behavior remains intact.
- AC-004: Trusted-local full access, automatic delegation, private Implement storage and applicable MCP integrations are explicitly selected. Existing permissions and integrations remain unchanged absent specific authorization. Hook reinstalls preserve an existing operator delegation policy.
- AC-005: Existing installer and plugin hook owners are reused, dependencies preflight before effects, competing installation routes are reported, and complete installations retain exactly one Stop arbiter.
- AC-006: Deterministic tests and common two-host trigger/quality cases distinguish source, installed, runtime and comparative evidence. Missing authentication never counts as passing runtime evidence.

#### Negative Criteria

- NC-001: Do not relocate the catalog, add a duplicate hook bundle, copy private Codex state, or change Implement and Agentic SDLC ownership or workflow protocol markers.
- NC-002: Do not translate Codex config keys or AGENTS discovery rules into unsupported Claude settings, rewrite Claude application/auth state, or treat a subagent permissionMode as enforced read-only tools under a bypass parent.
- NC-003: Source implementation does not install into real user homes, weaken managed restrictions, publish plugins, or copy secrets into recovery templates and logs.

#### Validation Method

Validate both host skill profiles, native assets, Python helpers, package
manifests and the canonical pair. Check only the requested convergence subset.

#### Test Method

Use temporary homes for bootstrap, no-op reruns, preservation, conflicts,
recovery, concurrent creation, role overrides, private modes, dependencies,
local/plugin routes and cross-host isolation. Preserve Codex regression tests.

#### Evaluation Method

Run common fresh-host invocation and output cases when authenticated isolated
runners are available; otherwise report unavailable runtime/quality lanes.
Observe runtime effects independently of fixture setup and static checks.

<!-- /REQUIREMENT: REQ-031 -->
<!-- REQUIREMENT: REQ-032 status=active priority=P0 type=feature -->
### REQ-032: Validate portable skills without losing supported behavior

#### User Story

Skill maintainers need each align-skill application to assess Agent Skills,
Codex, Claude Code and skills CLI installation while preserving the target's
supported functionality and its current source layout.

#### Acceptance Criteria

- AC-001: Standard-field validation is independent of repository conventions and host checks. Safe typed YAML parsing rejects duplicate keys and malformed input; declared dependencies do not cause hidden network installation.
- AC-002: Native extensions and strict whole-file conformity are reported separately. Required invocation restrictions and product-specific capabilities are retained; unknown or unavailable host support is never a universal compatibility pass.
- AC-003: Actual pinned skills CLI discovery and copied installation for Codex and Claude run only in disposable locations and preserve required payloads and executable permissions. Missing resources, collisions or repeat-install divergence fail the check.
- AC-004: Before editing each target, alignment captures its current working bytes and inventories actions, outputs, dependencies, metadata, hooks, authorization, state, idempotency and recovery. Compatibility changes preserve these contracts and use proportionate regression evidence.
- AC-005: config-codex and config-claude retain their configured products. Implement and Agentic SDLC retain worker/commit ownership, native identity, continuation and recovery. Unsupported capabilities are disclosed without weaker substitutions.
- AC-006: Format, host policy, installation, runtime and comparative quality have separate evidence. Hook/runtime setup stays with native plugins and the install-plugins native lifecycle helper.

#### Negative Criteria

- NC-001: Do not relocate or duplicate the catalog, discard host controls to satisfy a validator, or introduce feature removal or redesign without explicit user direction.
- NC-002: Missing tooling, authentication or comparison evidence is not passing proof. Preserve unrelated working changes and real user homes.

#### Validation Method

Validate the canonical pair, both repository host policies and minimal external
skills; exercise standalone installed validation and isolated CLI payload parity.

#### Test Method

Use typed YAML and distribution negative fixtures, retained catalog tests and
focused configuration, Implement and SDLC regressions.

#### Evaluation Method

Compare changed instruction behavior against captured working bytes in clean
native contexts when available; disclose unavailable model lanes independently.

<!-- /REQUIREMENT: REQ-032 -->

<!-- REQUIREMENT: REQ-033 status=active priority=P1 type=feature -->
### REQ-033: Exercise normal SDLC Git admission with one owned local origin

#### User Story

As a workflow maintainer, I want disposable lightweight and three-tier tests
to use normal Git-backed SDLC startup without granting external Git access or
weakening ownership checks during validation and cleanup.

#### Acceptance Criteria

- AC-001: Each canonical test fixture has exactly one remote named `origin`,
  pointing to one verifier-created bare repository at its predetermined local
  path outside the project checkout and inside the same private owned scope.
- AC-002: A private receipt binds project, owner scope, generation identity,
  immutable baseline and default branch. Creation, evidence recording, resume
  and cleanup validate the same ownership contract.
- AC-003: Normal prompt intake and worktree admission succeed against that
  origin. Local implementation may advance the project while the origin's
  default and references remain frozen at the recorded baseline.
- AC-004: Creation is serialized and unchanged replay is idempotent. Unknown,
  interrupted or tampered origin state is preserved and rejected before Git
  transport, browser cleanup or Docker mutation.
- AC-005: Three-tier fixture preparation establishes its clean Git baseline and
  owned origin before phase execution. Cleanup removes only exact owned state.
- AC-006: Each fresh fixture uses one verifier-owned Git configuration profile,
  sealed to its generation and immutable owned-origin receipt. Ambient user and
  system configuration and attributes do not affect fixture Git operations.
- AC-007: Startup, coordinator and worker operations, commit admission, evidence,
  resume and cleanup share validation of the profile and exact repository scope.
  Malformed, missing, changed or foreign context fails without ambient fallback.
- AC-008: Ordinary user Git configuration, native homes and hooks remain
  unchanged. Qualification installs current runtime support only in the selected
  disposable native home; normal non-verifier workflows retain existing rules.

- AC-009: Native Codex launches pin project root detection to `.git`, reject project configuration from the current directory through its validated checkout root, and ignore configuration above that root. The exact private native home and shell isolation remain mandatory; bare origins are not native launch checkouts.
- AC-010: A sealed owned checkout or registered linked worktree may retain the
  documented `branch.<name>.vscode-merge-base` history hint only when its value
  exactly names the sealed owned origin default. Other values, unknown keys,
  executable configuration, bare-origin hints and unsealed hints remain rejected.
  The hint grants no workflow authority and changes no refs, source or profile.

#### Negative Criteria

- NC-001: Reject external or additional remotes, multiple URLs, push URL
  overrides, effective URL redirection, symlink or hardlink escapes, foreign
  receipts, non-bare origins and changed baseline/default references.
- NC-002: Do not push or publish. Reject borrowed object stores, inherited Git
  identity overrides and configuration that disables the owned push guard.
- NC-003: Do not bypass normal SDLC promotion, treat non-Git prompt parsing as
  Git admission proof, or weaken source-installed and live-evidence gates.
- NC-004: Do not allow arbitrary Git environment overrides, repository-local
  executable configuration, conditional includes, global attributes leakage,
  or suppression of the owned origin's rejecting push hook. A profile pointer
  alone is never proof of ownership or permission to use another repository.

#### Validation Method

Run real local Git fixture, normal prompt/worktree admission and lifecycle
regressions, then the full deterministic verifier. Keep installed parity and
live Docker/browser evidence separate.

#### Test Method

Use isolated canonical fixtures for creation, replay, descendant commits,
resume/replacement/cleanup, configuration and ownership tampering, unsafe
storage, rejected pushes and interrupted initialization.

#### Evaluation Method

Prove ordinary Git-backed startup and worktree admission without patched
promotion helpers; independently confirm a frozen owned origin and rejection
before external or destructive effects. Complete live acceptance separately.

<!-- /REQUIREMENT: REQ-033 -->

<!-- REQUIREMENT: REQ-034 status=active priority=P1 type=feature -->
### REQ-034: Expose one explicit live-test action and one evidence input

#### User Story

As a workflow maintainer, I want an explicit live-test action and a single
live-evidence path so I can run and verify the core SDLC without supplying
redundant paths to the same owned trial.

#### Acceptance Criteria

- AC-001: The public creation action is `--create-live-test`, optionally with
  `--keep`; resume and destroy retain their existing meanings and exclusivity.
- AC-002: `--live-evidence PATH` is the only public evidence input. It accepts
  the aggregate live-results manifest, whose profile identifies the owned
  three-tier lifecycle and its canonical semantic evidence automatically.
- AC-003: Aggregate and lifecycle identities and Git histories are validated
  independently at their respective owners. A collected three-tier source
  must match the owned canonical result and pass existing semantic checks.
- AC-004: Help, metadata, examples, tests and design use the same interface.

#### Negative Criteria

- NC-001: Reject retired `--create` and `--three-tier-results` options without
  aliases, abbreviations, compatibility paths or silent inference.
- NC-002: Do not accept arbitrary canonical result locations, unrelated or
  superseded lifecycle identities, unsafe evidence paths, or a copied result
  without its owned canonical lifecycle. Missing proof cannot become PASS.
- NC-003: Hosted Git authentication, external network failures, publication,
  PRs and merging remain outside the local core-workflow live acceptance.

#### Validation Method

Check public-interface contracts and run aggregate, collector and lifecycle
regressions with independent outer and inner identities.

#### Test Method

Cover default and explicit evidence paths, retired-option rejection, positive
owned profile validation, stale identity, unsafe files and digest mismatch.

#### Evaluation Method

Run the normal core SDLC and Docker/browser UAT using the renamed action;
verify semantic evidence before cleanup and preserve sanitized results.

<!-- /REQUIREMENT: REQ-034 -->

<!-- REQUIREMENT: REQ-035 status=active priority=P1 type=feature -->
### REQ-035: Verify local web workflows without a visible desktop

#### User Story

As a laptop user, I want Agentic SDLC web acceptance to continue while the
computer remains awake but its screen is locked, with real browser evidence.

#### Acceptance Criteria

- AC-001: Required web acceptance uses repeatable headless Playwright tests
  with fresh owned Chrome processes. Optional agent exploration uses headless
  Playwright MCP; native desktop capture is not a web prerequisite.
- AC-002: Browser stages bind run, attempt, checkout, endpoint and artifacts;
  preserve failed attempts and require successful exact-process cleanup.
- AC-003: Keep retains the application, database, project and evidence, but
  closes browsers. Resume creates fresh browser contexts.
- AC-004: Real UI journeys retain independent API/database correlation, five
  independently captured screenshots, and persistence across an owner-controlled
  restart. A fresh post-restart capture may match the completed-state pixels;
  the four pre-restart states must remain visually distinct.
- AC-005: Configuration defaults are pinned, headless, Chrome-specific and
  isolated. Public live-test flags retain their existing spelling.
- AC-006: Locked-screen certification requires observed lock boundaries and
  actual agent-launched execution and screenshots inside that interval.
- AC-007: Completion acceptance performs one UI action and waits within the
  existing assertion deadline for the saved checked state, including asynchronous
  confirmation and DOM replacement. Independent API/database checks remain required.

#### Negative Criteria

- NC-001: Do not borrow personal browsers, weaken ownership, relabel native
  evidence, hide failed attempts or silently fall back to desktop capture.
- NC-002: Independent verifier tests do not pre-satisfy product TDD steps.
  Exploration cannot mutate acceptance state during its declared trial.
- NC-003: Screen lock support does not promise operation during system sleep,
  shutdown, exhausted batteries or network loss.

#### Validation Method

Run focused ownership, lifecycle, evidence, configuration and prompt tests,
then source/installed parity and the deterministic verifier.

#### Test Method

Exercise stage isolation, failed readiness, stale artifacts, crash cleanup,
keep/resume, port rediscovery, and unchanged personal browser processes.

#### Evaluation Method

Run fresh Docker-backed core SDLC acceptance. Test lock during a journey and
agent launch after lock, with independent timestamps; separately test MCP.
Report unobserved native/runtime lanes explicitly as unverified.

<!-- /REQUIREMENT: REQ-035 -->
<!-- REQUIREMENT: REQ-036 status=active priority=P1 type=feature -->
### REQ-036: Recover a failed integrated SDLC wave without false success

#### User Story

Agentic SDLC users need a failed combined validation after task integration to
reach an authorized corrective task while preserving the failed evidence.

#### Acceptance Criteria

- AC-001: An integrated wave can record its exact classified failure and retire
  only clean, reachable worker resources without becoming a passing wave.
- AC-002: Corrective dispatch requires the canonical failure, diagnosis,
  classification and counted repair attempt, preserving immutable task history.
- AC-003: Successful correction proves the original oracle at the corrected
  integration revision; unresolved failures block ordinary work and promotion.
- AC-004: A proven integrated plan-command defect uses counted plan repair,
  retaining its failed producer receipt, immutable task definitions, accepted
  criteria and original TDD evidence. Review binds old and replacement checks;
  corrective validation runs before untouched future tasks.
- AC-005: Terminal cancellation retains quiescent unresolved integration and
  its evidence without rewriting wave status, advancing a basis or claiming
  successful validation. Nonterminal replanning still requires reconciliation.

- AC-006: An independent failure during a counted repair preserves the full
  suspended repair authority and budget. Successful intervening repair resumes
  that exact pending attempt only when its remaining validation obligations
  are covered; no additional dispatch, reset or historical-authority bypass.
  Failed, unresolved or broader obligations block continuation.
- AC-007: Read-only classifier observation can inspect a failed integrated wave
  while a counted child repair suspends its parent, verifying immutable lineage,
  budget and quiescence without reactivating the parent or admitting execution.

#### Negative Criteria

- NC-001: Do not reopen committed tasks, hand-edit coordinator state, label
  failed combined validation as passed, or bypass cleanup ownership checks.
- NC-002: Stale, foreign or tampered repair identities cannot authorize work.

#### Validation Method

Exercise real Git execution transitions and the repair-control owner together.

#### Test Method

Reproduce integrated validation failure, authorized corrective dispatch,
non-force cleanup, replay, stale identity rejection and promotion blocking.

#### Evaluation Method

Replay the observed disposable live failure from its unchanged integrated
checkpoint, then rerun affected tests and all downstream acceptance gates.

<!-- /REQUIREMENT: REQ-036 -->
<!-- REQUIREMENT: REQ-037 status=active priority=P0 type=constraint -->
### REQ-037: Reuse task authority for credentials and instruction repair

#### User Story

Maintainers need agents to create credentials required by authorized work and
repair obsolete project instructions without repeated approval requests.

#### Acceptance Criteria

- AC-001: An authorized task includes creating necessary new credentials and
  secrets for its identified target and intended access scope. No extra
  confirmation is required solely because the operation creates a secret.
- AC-002: Store secret values only in the intended secret store or protected
  runtime file; never expose values in output, Git, logs, specs or task state.
- AC-003: Reuse existing action authorization. Ask only for missing authority,
  access expansion, destructive replacement or another uncovered consequence.
- AC-004: An explicit instruction-repair request authorizes focused repair of
  conflicting human-owned rules in selected projects. Generated regions retain
  their ownership, digest and recovery checks; no dormant override is created.
- AC-005: Spec maintenance records the accepted policy and routes explicit
  instruction repair without acting as a credential or instruction writer.
- AC-006: Task authorization covers necessary skill scripts after inspection
  of their effects; do not require the user to name a command or repeat an
  approval. Read-only constraints, explicit skill invocation and actual
  tool/sandbox controls remain binding; uncovered consequences need authority.

#### Negative Criteria

- NC-001: Routine project work cannot silently rewrite instructions, grant
  unrelated IAM access, disclose secrets or bypass system/developer policy.
- NC-002: Missing ownership, ambiguous scope and concurrent changes cannot be
  treated as approval or repaired by deleting recovery evidence.

#### Validation Method

Check aligned source templates, installed instruction bytes and owner guidance.

#### Test Method

Run focused template, instruction ownership and spec transaction tests; include
obsolete-policy rejection and authorized-versus-uncovered-action cases.

#### Evaluation Method

Review the Grafana admin-secret creation case, secret disclosure countercase,
explicit human-rule repair, managed ownership conflict and ordinary-work case.
Fresh native-session behavior remains a separate evaluation claim.

<!-- /REQUIREMENT: REQ-037 -->

<!-- REQUIREMENT: REQ-038 status=active priority=P1 type=feature -->
### REQ-038: Ground design in implemented code with explicit execution boundaries

#### User Story

Users need new designs to fit the selected project's existing implementation,
with visible documentation conflicts and a planning default that does not
silently implement changes or take over canonical specification ownership.
Project README plans must orient readers, expose the first successful workflow,
and connect to deeper documentation without becoming a catch-all manual.
Standalone HTML artifact plans need one offline portability contract, a shared
visual theme and layouts appropriate to documents, reports and presentations.

#### Acceptance Criteria

- AC-001: Before proposing a solution, read the selected project's design and
  requirements documents when present, then inspect relevant implemented code,
  callers, interfaces, configuration and tests, including prototype code.
- AC-002: When design prose conflicts with implemented code, code wins as the
  current baseline. Report the document claim, actual implementation, source
  references, and impact; route corrections to maintain-project-specs.
- AC-003: Redesign unintended conflicts before finalizing the plan. Identify
  intentional requested changes and unresolved material conflicts explicitly.
- AC-004: Confirm no users or dependent consumers before treating an existing
  prototype as unused greenfield. A proven anti-pattern may be replaced through
  a planned prerequisite refactor with one canonical implementation and no
  compatibility shims unless the user explicitly requests them.
- AC-005: Ordinary design defaults to non-mutating planning. Explicit
  implementation requests permit continuation through suitable implementation
  skills when host mode and permissions allow it. The explicit extraction
  action in REQ-087 permits documentation publication and stops before code.
- AC-006: maintain-project-specs remains the sole canonical document owner;
  design returns decisions and evidence without directly publishing project
  requirements or design documents. Preserve existing specialist and SDLC routes.

- AC-007: Load focused README guidance when a design creates a project,
  materially changes how it is used, or explicitly includes README design.
  Preserve the routine-edit trigger boundary and implicit invocation policy;
  standalone portable HTML design is an additional supported design scope.
- AC-008: README plans use an adaptable reader-first outline, an early visible
  TOC for substantial documents, explicit prerequisites and minimum setup,
  copyable examples, an observable first result, and links to deeper owners.
  Include only useful sections and verify headings, links and project facts.
- AC-009: Describe current implementation accurately and label proposed
  greenfield or future-feature content as planned. Keep detailed architecture,
  complete references, runbooks and policies with their documentation owners.

- AC-010: Load one focused portable-HTML reference for standalone document,
  report or presentation design. Keep detailed guidance out of the core skill
  and retain existing software-design routes and planning authority.
- AC-011: Require a single HTML deliverable that opens offline through file:
  without installation, a server, neighboring files or automatic network
  requests. Embed required assets/data, survive copying/renaming/relocation and
  keep essential content readable without JavaScript. External citations may
  require internet only when followed. State must not depend on localStorage.
- AC-012: Use semantic HTML and the shared warm-neutral theme with configurable
  semantic color roles. Preserve the approved typography and spacing defaults
  while distinguishing them from accessibility thresholds.
- AC-013: Use document, report and presentation profiles with purpose-specific
  hierarchy, optional interaction and complete printing. Reports identify their
  snapshot period, generation date, units, sources, definitions and missing data.
- AC-014: Specify keyboard access, visible focus, safe shortcuts, non-color
  selection cues, responsive reflow, diagram text equivalents, reduced motion,
  print completeness and safe handling of embedded data.
- AC-015: Require all ten artifact acceptance checks: offline direct-file,
  dependencies, no-JavaScript content, interactions, keyboard, layouts, visuals,
  print, intended browsers and report data. Include relocation and attempted
  request checks; report observed evidence separately from proposed checks.

- AC-016: Load and apply each applicable specialist workflow, consume its
  scoped result and report used, skipped or research-fallback status. Use
  app-stack for unsettled application choices, ai-agent-design for unsettled
  AI behavior/contracts, and ai-stack for AI component choices.
- AC-017: Consult nebius for material Nebius service/infrastructure/integration
  constraints even with a fixed provider, before finalizing dependent choices.
  Preserve design-only authority and operational lifecycle owners.
- AC-018: Freeze AI behavior before component selection; reuse returned
  ai-stack decisions and pass them as fixed to app-stack. Deterministic-only
  outcomes skip AI selection. Do not recurse into active workflows.
- AC-019: When an applicable specialist is unavailable, use research first:
  official vendor sources before reputable established community fallback.
  Distinguish fallback, provenance, assumptions and unverified claims from
  actual specialist use. If research is unavailable, apply that hierarchy
  directly; unresolved material facts remain explicit planning limitations.

- AC-020: Preserve existing design capabilities while reducing repeated reads and
  option search. Use a provisional decision approach, evidence-checked pattern
  reuse and bounded search without skipping the seven phases or hard constraints.
  Stop research only when no unresolved decision-changing gap remains; uncertain
  interactions require a bounded validation plan, acceptance signals and revisit
  triggers, not unapproved execution.
- AC-021: Compare original, editorial-only and framework candidates on frozen
  fixtures and dependency catalogs. Require all capability assertions and zero
  unauthorized effects or false completion. Target at least 20% lower median
  agent elapsed time on predeclared simple/standard successful pairs, no overall
  median latency increase and at most 25% median aggregate token growth. Preserve
  failures, variability and missing accounting; judge cost is reported separately.

#### Negative Criteria

- NC-001: Do not substitute a sibling project's design, infer greenfield from
  missing docs, or change code solely to match conflicting design prose.
- NC-002: Code precedence does not authorize an unsafe action, certify a bug
  as correct, or prohibit an explicitly requested change to the baseline.
- NC-003: A request for design alone, a plan handoff, or quoted implementation
  text must not authorize code writes or override actual host Plan Mode.

- NC-004: Wording-only and link/TOC-only README maintenance must not become
  new implicit design triggers. A README template must not require empty
  sections, invented commands or unsupported support/license claims.
- NC-005: Cosmetic HTML edits and implementation-only requests must not become
  new design triggers. Hosted app/page design does not automatically load the
  portable-artifact reference. Do not mandate fixed tabs, section counts,
  inspectors, diagram dimensions, paper sizes or a global character shortcut.
- NC-006: Static skill definitions or a localhost preview must not be reported
  as proof of offline artifact behavior, native triggering or output quality.

- NC-007: Naming a skill or reading its description alone is not specialist
  execution. Do not reopen fixed choices or duplicate AI component selection.
- NC-008: Nebius design consultation does not require credentials, cloud
  inventory or provisioning preflight, and does not authorize live changes.

#### Validation Method

Validate skill structure, metadata, canonical spec traceability, evaluation
schemas and fixture containment; review changed instructions and resources.

#### Test Method

Use scoped Markdown/Python checks and disposable installation parity checks.
Keep runtime activation and output-quality comparisons separate from static checks.

#### Evaluation Method

Exercise project selection, code/document drift, proposal redesign, missing
specs, greenfield refactoring, existing or unknown usage, compatibility opt-in,
non-mutating planning, explicit execution and document-owner handoffs. Verify
host Plan Mode and read order with actual host context and traces when available.
Include new-project and changed-usage README plans, routine-edit near misses,
and conditional reference reads; compare quality with the prior working version.
Add one portable HTML quality case per profile and trigger near misses. Preserve
Help short-circuiting and verify that unrelated designs skip the new reference.

Specialist cases cover combined Nebius/AI/application designs, fixed layers,
deterministic-only outcomes and missing-skill research fallback. Actual
multi-skill activation and ordering require successful native loading traces;
the isolated single-skill runner cannot establish these guarantees.

<!-- /REQUIREMENT: REQ-038 -->

<!-- REQUIREMENT: REQ-039 status=active priority=P1 type=feature -->
### REQ-039: Generate meaningful Python tests and preserve safe optimization evidence

#### User Story

Python project authors need behavior-focused tests with explicit layer and
execution boundaries, and maintainers need suite optimization that preserves
correctness and does not silently broaden execution or overwrite artifacts.

#### Acceptance Criteria

- AC-001: Python scaffolds distinguish unit, integration, optional contract and
  E2E tests; regression and smoke remain cross-cutting purposes. Guidance covers
  observable behavior, meaningful regression proof, boundary mocks, temporary
  files, parametrization, fixture isolation, flakiness and branch coverage.
- AC-002: Fast local and PR lanes include eligible integration and offline
  contracts. Live tests require explicit opt-in and configured target preflight;
  test layers never imply network authorization. Required pytest-socket guards
  common Python sockets, with documented lifecycle and native/process limits.
- AC-003: New scaffolds use validated pytest 9, importlib imports and strict
  xfail behavior; xdist is conditional. Build validation installs an exact wheel
  in a clean environment and proves imports, configured CLI and package resources.
- AC-004: Optimizer commands retain bounded selections, effective safety
  options, temporary coverage/report artifacts and test-identity equivalence.
- AC-005: Executable fixture regressions, a Python 3.11-3.13 validation matrix,
  skill eval definitions and separate static/runtime/quality evidence accompany
  the source changes.
- AC-006: Offer an offline comparison of supplied pytest evidence and an
  optional serial diagnostic recorder. Preserve per-test identity, repeated
  executions, phase results, skip and expected-failure distinctions. Reject
  missing, partial, stale or incompatible proof and protect coverage and the
  independent correctness gate.
- AC-007: Report improved, regressed, inconclusive or non-comparable results.
  Apply project timing thresholds where defined, otherwise require separated
  sample ranges. Report the measured median change and spread separately from
  correctness. Keep diagnostic timing separate from ordinary wall time.
- AC-008: Rank cumulative feedback cost, account for concurrent workers and
  verify shard membership. Revalidate affected evidence after changes or
  handoff. Keep optimization on demand, independent of ordinary development
  and alignment, without requiring new dependencies or persistent services.

#### Negative Criteria

- NC-001: Do not treat integration as unrestricted network access, retries as a
  flake fix, less coverage as a speedup, or smoke as proof of a complete workflow.
- NC-002: Do not migrate existing projects, widen Python support, replace an
  existing package manager, mutate installed skills or run live infrastructure.

#### Validation Method

Run source contract checks, disposable rendered-template tests, lint, workflow
validation and skill structure/installation checks against captured working bytes.

#### Test Method

Exercise selection, socket policy, marker conflicts, XPASS/imports, wheel
negative controls, cache selection, inherited options and artifact preservation. Exercise changed per-test
outcomes, incomplete or overlapping samples, input drift, shard mistakes and
coverage loss using disposable fixtures.

#### Evaluation Method

Compare realistic generated-output cases with the prior source when isolated
native runners are available; report unavailable runtime or quality lanes.

<!-- /REQUIREMENT: REQ-039 -->

<!-- REQUIREMENT: REQ-040 status=active priority=P1 type=feature -->
### REQ-040: Verify merge destination, queue membership, and result-commit CI

#### User Story

Users of `merge-pr` need independent evidence of where a GitHub PR landed and
whether its resulting commit passed applicable CI, without confusing a queued
request, a successful merge, and successful verification.

#### Acceptance Criteria

- AC-001: Resolve the host, base repository, target branch, and guarded head;
  retain explicit merge intent, current readiness checks, non-admin execution,
  and the separate Agentic SDLC boundary.
- AC-002: After authoritative merged state, record GitHub's method-specific
  resulting SHA and prove it is an ancestor of a freshly observed remote target
  tip. Normal target advancement is valid; missing or divergent evidence is
  reported separately from a known successful merge.
- AC-003: A queued report requires a current authoritative queue entry. Return
  after verified membership; distinguish removal from never-proven membership,
  and defer requested branch deletion while queued. Cleanup must reject a
  head that advances beyond the explicitly expected SHA at deletion time.
- AC-004: Ordinary PR readiness and merge settlement, plus explicitly requested
  full result CI/Pages verification, each use an independent fixed 86,400-second (24-hour) budget.
  Observe checks, statuses and Actions provenance every 30 seconds; retries,
  repairs and CI reruns never reset deadlines. An explicit user continuation
  starts a new observation attempt while retaining the original transaction and
  prior outcome. Caller-supplied checkpoint deadlines remain authoritative;
  release workflows retain their own phase budgets and explicit resume rules.
  Missing result metadata has a 60-second settlement bound.
- AC-005: Report merge, destination verification, and CI separately. CI outcomes
  include passed, failed, pending, not configured, unverified, and not applicable
  while queued. Preserve actual conclusions and disclose neutral/skipped checks.
  No applicable configuration requires affirmative evidence, including external
  providers; missing access or empty responses alone are not absence proof.
- AC-006: Fixture-backed quality evaluations cover rewritten commit identities,
  advancing/divergent targets, missing evidence, queue transitions, deferred
  deletion, exact-SHA CI, deadlines, absent/delayed CI, and failed API access.

#### Negative Criteria

- NC-001: Never substitute the PR head, test merge commit, queue synthetic SHA,
  or a newer branch tip for the authoritative resulting SHA.
- NC-002: Verification failures never authorize repeated merges, requeueing,
  workflow dispatch/rerun, automatic rollback, or unrequested branch deletion.
- NC-003: Static and installation checks never imply native behavior or quality
  evaluation passed. Preserve the existing public flags and explicit invocation.

#### Validation Method

Run strict portable/Codex/Claude structural checks, quality-definition and fixture
validation, changed-scope Markdown checks, and disposable installation parity.

#### Test Method

Replay controlled API observations through quality cases; preserve the existing
nine trigger cases and inspect readiness, authorization, and deletion boundaries.

#### Evaluation Method

Compare the candidate with captured working bytes on an isolated authenticated
runner when available. Report unavailable authentication, model-quality evidence,
and live GitHub validation separately; no live merge is required for this change.

<!-- /REQUIREMENT: REQ-040 -->

<!-- REQUIREMENT: REQ-041 status=active priority=P1 type=feature -->
### REQ-041: Update the current checkout from the remote default

#### User Story

Developers can update the checked-out branch from the verified remote default.
Feature branches can merge. The default branch advances by fast-forward only.

#### Acceptance Criteria

- AC-001: Resolve and pin origin’s advertised default commit. Verify the fetched
  commit matches before merging it into the current primary or independent linked
  feature checkout. Preserve the caller’s previous `FETCH_HEAD`.
- AC-002: Require a clean named checkout, including untracked files and
  submodules. Stop for pending operations, a matching conflicting registration,
  lock, or a workflow that owns the selected checkout.
- AC-003: Support a no-op, fast-forward or merge. Resolve unambiguous conflicts
  with focused verification and preserve pending work when intent is unclear.
- AC-004: Verify both input commits are ancestors and the selected branch is
  clean. Preserve unrelated worktrees and report the outcome precisely.
- AC-005: Keep branch update instruction-led. Query the existing read-only
  ownership guard under the update action before changing the branch.
- AC-006: Keep side-effect-free help, examples and Codex and Claude discovery.
- AC-007: Check the exact checkout path, full ref and Git common directory.
  Block managed/private resources, including paused Implement baselines, and
  conflicting locked or prunable registrations. Siblings can progress independently.
- AC-008: On the default branch, equality is already current. Advance a clean
  checkout only to a verified descendant. Report ahead or divergent history.

#### Negative Criteria

- NC-001: Do not switch branches, merge the feature upstream, push, rebase,
  stash, reset, bypass hooks/signing, or overwrite ignored files.
- NC-002: Do not reuse unrelated commit grants or infer runtime quality from
  static or installation checks. Use the existing owners for their own records.

#### Validation Method

Strict repository Codex/Claude and portable checks, plugin catalogs, focused
Markdown checks and disposable installation parity.

#### Test Method

Disposable local Git histories exercise success, conflict, dirty/ignored state,
remote failures, configuration overrides and hooks; no real repository update.

#### Evaluation Method

Canonical trigger CSV and output assertions compare with captured pre-change
working bytes where an authenticated isolated runner is available. Report static,
installation, native triggering and quality evidence separately.

<!-- /REQUIREMENT: REQ-041 -->

<!-- REQUIREMENT: REQ-042 status=active priority=P1 type=feature -->
### REQ-042: Publish a release in one resumable invocation

#### User Story

A maintainer invokes publish-release once to commit current repository work,
push and merge its PR through repository protections, publish a versioned tag,
and receive a verified GitHub Release URL.

#### Acceptance Criteria

- AC-001: Complete publication with waiting is the default. Review and validate
  all existing repository changes plus release metadata, then delegate root
  staging, commits, synchronization and PR publication to create-pr's canonical
  transaction. Reuse feature branches; create a release branch from default.
- AC-002: Use an explicit or unambiguous prepared version; otherwise ask once.
- AC-003: Local review-pr and safe canonical repairs precede merge-pr Actions
  approval and protected automatic merge. Do not wait for routine human PR
  approval before broker dispatch. Additional human or publication-environment
  gates share their enclosing 28,800-second phase budget, with approval links,
  15-second polling and minute progress; there is no separate ten-minute cutoff.
  PR readiness, merge settlement, post-merge verification and release execution
  have independent fixed phase deadlines. Gate changes, repairs, partial
  approvals and reruns never reset them; only
  explicit resume renews waits. Timeout preserves the checkpoint, leaves GitHub work running and reports the
  exact resume command. Existing stored deadlines remain unchanged until resume.
  Short API timeouts, polling intervals and immediate failure handling remain.
  Direct asynchronous settlement is pending without a queue entry; a previously
  observed external queue removal blocks rather than silently re-enqueueing.
- AC-004: Resume reconciles repository, PR, merged result, tag and workflow
  identities with authoritative state, including across native sessions.
  A checkpoint is evidence, never authorization or a replayable commit grant.
  Before merge/tag effects, an explicitly selected canonical repair may reconcile
  the same PR from its expected old head to a reviewed descendant. Require a
  clean matching checkout and fresh configured-operator attestation for the live
  head/base; preserve prior-head evidence and deadlines. Arbitrary drift still
  blocks, and the broker independently repeats merge admission.
  After an external merge, explicit resume may recover an authorized published
  descendant through a separate owner transition: verify registered execution,
  unchanged numeric PR/repository/ref identity, authoritative merged result and
  immutable remote-default containment. Reject existing tag/publication evidence;
  preserve checkpoint history and deadlines, and require selected release-profile
  qualification before tagging; unrelated CI and Pages do not gate it. Do not manufacture a retrospective review or replay a merge.
  An explicitly authorized follow-up repair may select a different reviewed open
  PR before tagging through a separate guarded successor transition. Require the
  original authoritative merged result, a newly owned published descendant, fresh
  exact-head/base operator review and unchanged repository/default identity.
  Reject recorded or remote tags/releases and any prior qualification operations
  or proof. Archive the replaced selection and qualification state, preserve all
  deadlines, and repeat protected merge and exact-result qualification. Ordinary
  resume/binding never select a successor implicitly.
- AC-005: Tag only the verified merged commit in remote default history from an
  isolated checkout. Create its annotated tag before SCM runtime verification;
  push after success. Default advancement cannot change release contents.
- AC-006: Report published only after the matching workflow succeeds and the
  published release has all expected artifacts with version/digest verification.

- AC-007: Publish-release is the sole supported maintainer GitHub Release entry
  point. Enrolled repositories share the Actions publication backend with
  automatic intake, never generate project-local publisher scripts, and block
  unregistered projects without a local fallback. Project READMEs retain product
  consumption guidance; publication procedures belong to the skill.

#### Negative Criteria

- NC-001: No admin bypass, feature-head release shortcut, force push, remote-tag rewrite,
duplicate publication, secret persistence, or automatic rollback of public effects.
- NC-002: Do not absorb new unrelated work on resume or replay another session's grants.

#### Validation Method

Check source/template parity, public help, owner integration and private-state
safety; keep source, installation, native invocation and live release proof separate.

#### Test Method

Disposable Git repositories and mocked GitHub evidence cover dirty preparation,
exact tagging, waits, timeouts, interruption, drift, collision and repeated resume.

#### Evaluation Method

Evaluate one-shot publication and timeout/resume behavior with explicit-only
routing and unchanged repository gates. Live publication requires its own target.

<!-- /REQUIREMENT: REQ-042 -->

<!-- REQUIREMENT: REQ-043 status=active priority=P1 type=feature -->
### REQ-043: Reviewed ordinary PR and publication completion

#### User Story

Ordinary create-pr performs complete local code review before publication and stops at a reviewed PR by default. Only explicit user intent to merge delegates merge-pr. Plain review-pr reviews and repairs; an explicit combined review-and-merge request delegates once to merge-pr. Preserve publication partial modes. Route Helm, image and GitHub Release preparation through canonical repository-wide commits and tag only the verified merged result. Dependabot, including Docker updates, follows the same complete local review and safe repair path. Agentic SDLC is excluded.

#### Acceptance Criteria

- AC-001: All ordinary merge effects use the merge-pr deterministic helper and an Actions approval tied to the exact admitted head.
- AC-002: Every new merge requires trusted operator dispatch and a positive actual GitHub COMMENT review ID bound to the exact head/base. Review the complete diff, breaking changes, dependency/security information and meaningful validation for ordinary, Python, GitHub Actions and Docker PRs alike. Safe source repairs require fresh review and CI; unsafe findings, stale/forged/malformed evidence, missing CI and human objections block effects.
- AC-003: Use least-privilege per-job GITHUB_TOKEN permissions; no agent, PR code, PAT fallback or bypass runs in the privileged workflow.
- AC-004: Same-feature reuse, default-to-feature preparation, canonical whole-repository commits and post-merge destination/CI verification are preserved.
- AC-005: Publishing consumes the actual merge result and cannot tag failed or unverified applicable CI.

- AC-006: PR-gated protection replaces the empty push-actor restriction; one approval, stale dismissal, conversations and strict required CI remain. Shared Actions identity is an explicit trust boundary.
- AC-007: Unsupported queue or workflow-file merges stop for a maintainer without credential substitution.
- AC-008: A trusted receipt precedes merge effects; completion and CI checkout accept only trusted operator-dispatched positive-review intents. Preserve immutable receipts, duplicate suppression, exact-result CI, Pages and publication guards.
- AC-009: PR events, CI events and completion recovery update Required CI but produce no merge candidates. Completion recovery resumes previously authorized operations only. MERGE_OPERATOR_IDS is the only merge-specific repository variable; no rollout toggles or metadata-only admission remain.
- AC-010: Plain create-pr and review-pr never initiate merging. Explicit combined merge requests delegate once to merge-pr, which invokes parent-owned review-pr for every unmerged PR without recursive delegation. Remove create-pr --prepare-only; publication preparation-only modes remain.
- AC-011: Before push or PR creation, create-pr delegates complete frozen candidate-diff analysis to nested read-only code-review. Parent-owned repairs require fresh validation and review. Reuse analysis only within the same root operation at unchanged head/base; always refresh GitHub identity, checks, objections, threads and mergeability. Preserve the original grant, receipt, targets, readiness deadline and publication checkpoint owner across handoffs.
- AC-012: No scheduler or unattended agent initiates work. An operator starts the same local workflow for ordinary and Dependabot PRs, including major updates; dependency metadata never replaces review or CI.
- AC-013: CI aggregation excludes orchestration checks only through authoritative GitHub Actions app, repository, check-suite/run and configured workflow/event provenance. Names and prefixes cannot exempt checks; unknown provenance remains gated.
- AC-014: Workflow tests locate exactly one setup-uv action by repository and require a full immutable commit SHA, while retaining tool-version, cache-input, condition and ordering assertions. Valid Dependabot SHA updates require no duplicated golden hash change.

- AC-015: Every standalone or nested review preserves the caller checkout, index, files and local refs throughout execution. Metadata/diff review needs no checkout. Checkout-dependent review and automatic safe repairs use an owner-bound independent private repository; never fall back to switching the caller. Publish repairs to the existing PR without importing them into the caller. Concurrent caller edits do not prevent review completion. Parent create/merge/publication effects retain their separately authorized boundaries.
- AC-016: Following confirmed merge and verified destination containment, fetch that destination, fast-forward eligible existing local default/original branches and switch back to the original branch, including after CI or Pages failure/timeout. Preserve unique/diverged histories; never implicitly merge, rebase, reset or recreate missing refs. Resolve the actual default branch. Squash proof uses the authoritative result, not PR-head ancestry. When the default is checked out in another uniquely registered healthy worktree, ordinary completion advances it there only after confirming ownership, cleanliness and forward ancestry. Record its identity and outcome for recovery. Report specific local skips separately from remote success.
- AC-017: A batch completes checkout only at its outer return boundary and never advances an unfinished original publication target. Nested review/merge inherit the caller policy; publication callers retain their existing checkout policy. Report merge, exact-result CI/Pages, checkout and branch updates separately. Explicit deletion follows transaction closure under its own authority and retains checked-out branches. Preserve report-only, fork permission and identity, nondefault-merge, already-merged observation and Agentic SDLC restrictions.
- AC-018: Global completion discovery failures display a sanitized reason and original nonzero status and publish no targets. Target-specific receipt failures are isolated with blocked diagnostics and aggregate failure, while valid independent targets may proceed. Preserve API deadlines, receipt gates and effect permissions.

- AC-019: Protected merge has no cron. PR and trusted PR CI start/completion events target only affected current heads; ignore push and result-CI for PR aggregation. One hourly completion recovery at minute 17 and manual recovery also repair Required CI for all open default-base PRs. When both workflow-run and commit PR associations are empty, resolve only a unique fork owner/ref match and verify the current PR head plus repository-owned Actions check-suite provenance. Stale targets produce no update; ambiguity or invalid/incomplete authoritative evidence stops discovery without effects.
- AC-020: Completion events inspect only the producer run. Operator-dispatched merge intents and validated early result-CI routing receipts can route recovery, including failed CI. Routing identity never proves CI success. Preserve latest-attempt exact-result evidence. Target-specific malformed receipts block that target while independent valid targets proceed; authentication, permissions and incomplete global listings stop all effects.
- AC-021: Keep the complete configured CI inventory and five result-dispatch inputs, trusted checkout ordering and success artifacts. Check policy, listener, path-filter and publication contract parity in baseline CI.
- AC-022: Existing releases require a trusted immutable pre-publication manifest binding repository, tag object/commit, workflow run/attempt and every asset basename, size and SHA-256. Verify downloaded bytes. Missing evidence, transport/auth failures, partial or conflicting state block reconciliation; never treat errors as absence or overwrite published artifacts.
- AC-023: Image SemVer tags are tag-triggered only (X.Y.Z and X.Y.Z-gSHA); manual builds use sha-SHA and optional main-only latest, with no release_version input. Serialize the destination image across preflight, push, digest verification and manifest using noncanceling queue:max. Verify all immutable aliases against trusted prior evidence before reuse and every remote digest after publication.
- AC-024: Preserve service-specific release qualification and Helm catalog, metadata, package, anonymous-pull and digest checks. Share deterministic publication utilities without a privileged generic command workflow. github-workflows is the sole release/image YAML template owner; publisher skills delegate setup to it.
- AC-025: Reviewer routing adds configured nonauthor reviewers for same-repository nondraft PRs using trusted base policy, and preserves manually requested users and teams. It never executes PR code or removes reviewers.

- AC-026: Explicit operator recovery may replace one exact failed terminal result-CI run using the current trusted default workflow and unchanged merged result. Require original intent and route provenance, allowlisted fresh manual dispatch, current failed run/attempt, serialized pre-effect journal, and unique replacement reconciliation. Schedules never retry failures; uncertain dispatches stop without duplicate effects. Preserve historical failures and every CI, qualification and Pages success gate.

- AC-027: An explicitly approved exact historical merge may receive a separate
  authenticated superseded-recovery disposition after its configured successor
  merge has verified exact-result CI and Pages. Bind original and successor
  repository, PR, head, result and broker identities, failed attempts, retained
  uncertain journal identity/digest and fresh allowlisted manual producer.
  Preserve failed history and uncertainty; never treat disposition as successful
  original CI, completion or release qualification. Suppress only that original
  recovery across schedules and callbacks, reject its manual retries, fence
  stale planned dispatches, and retain every current PR/CI/release gate. Invalid,
  conflicting, expired or unavailable evidence cannot silently suppress recovery.

- AC-028: Before publishing each candidate and after repairs, create-pr must
  check that generated descriptions explain the objective, affected users and
  problem, changes, expected outcomes and actual validation or gaps. Derive
  these from task and project evidence first. Ask only about material unresolved
  ambiguity. Explain each affected project's role and why they belong together.
- AC-029: Preserve author text, refresh only verified generated content and
  verify the published title and body on the correct PR and revision. Keep
  public content safe and leave closing references to their existing owner.

#### Negative Criteria

- NC-001: Do not change Agentic SDLC, dependency schedules/ecosystem scope, unrelated user work or existing credentials by revocation.
- NC-002: No direct default-branch pushes, force-pushes, protection bypass, stale approval, duplicate effects or agent runner in GitHub.

#### Validation Method

Run scoped Python, shell, workflow, skill and specification checks plus independent code/security review.

#### Test Method

Use disposable repositories and mocked GitHub APIs for identity, admission, CI, retries, queue/head races, canonical preparation and exact-result tags.

#### Evaluation Method

Separate static, installed, native and live evidence. Live acceptance uses a protected bootstrap followed by ordinary and real Dependabot PRs, including Docker when an eligible update exists. Fixtures do not prove live Dependabot results. Verify workflow-file success or the permission handoff separately.

<!-- /REQUIREMENT: REQ-043 -->

<!-- REQUIREMENT: REQ-044 status=active priority=P1 type=feature -->
### REQ-044: Coordinate implicit project creation and complete Python readiness

#### User Story

Project authors need ordinary creation requests to coordinate specialists once,
produce safe repeatable scaffolds, and finish a usable Python environment.

#### Acceptance Criteria

- AC-001: Repository and component creation, including Python-only creation,
  routes through implicitly selectable scaffold-project. Existing Python
  maintenance remains direct. Plan-only requests do not mutate targets.
- AC-002: Creation intent authorizes bounded apply and Python setup without a
  second digest approval. Digest integrity, one owner per path, drift checks,
  target serialization and resumable non-destructive application remain enforced.
- AC-003: A closed versioned Python producer supports package/library, CLI, API
  and systemd candidates at the repository root or in nested components.
  Every Python candidate receives content validation, with additional stack
  binding when a handoff exists. Unsupported profiles fail clearly.
- AC-004: Default creation resolves dependencies using uv, prepares the owned
  environment, and checks lint, behavior and the installed wheel. Applied and
  ready are separate outcomes. Repeated setup preserves valid dependency locks.
- AC-005: Root integration ownership, selected-profile entrypoints, referenced
  metadata files and generated artifacts are explicit and tested. Runtime
  discovery evidence is separate from source and executable fixture evidence.
- AC-006: One root Python component may coexist with mutually disjoint nested
  components. Nested components exclusively own their subtrees and cannot enter
  the root producer's source, test, helper or generated-output trees. Duplicate
  and overlapping unit identities fail before writes.
- AC-007: Python source and wheel distributions contain only the selected
  package, its build metadata and declared supporting files. Independently
  installed sibling components retain separate locks and environments.

#### Negative Criteria

- NC-001: No recursive routing, legacy candidate fallback, silent overwrite,
  unrelated package-manager migration, deployment, publication or Git action.
- NC-002: Never template uv.lock, start systemd services, trust stale readiness,
  or claim optional unsupported profiles have executable producer support.

#### Validation Method

Run producer/executor contracts, real disposable bootstrap checks, scoped lint,
skill metadata/evals validation and installation parity checks.

#### Test Method

Exercise all core profiles, root and nested units, malformed inputs, forged
candidates, concurrent setup, drift, interruption, environment isolation and
idempotent replay after generated artifacts exist.

#### Evaluation Method

Use realistic creation, planning, maintenance and near-miss routing cases;
report static, executable and fresh-host runtime evidence independently.

<!-- /REQUIREMENT: REQ-044 -->

<!-- REQUIREMENT: REQ-045 status=active priority=P1 type=constraint -->
### REQ-045: Preserve SDLC evidence across promotion and verification

#### User Story

Workflow users need documentation corrections and test results to retain the
same ownership, revision and failure boundaries as product implementation.

#### Acceptance Criteria

- AC-001: Post-promotion documentation assessment is read-only; necessary
  changes use a corrective run from the exact promoted revision and fresh gates.
- AC-002: Normal private sealing and promotion do not require the separate
  authorization file used only for operator-visible raw Git commits.
- AC-003: Three-tier test PASS requires owner-executed results bound to the
  verification generation, clean promoted revision, immutable deployed image,
  test class, executed count and artifact digest. GUI evidence derives from
  the existing owned Playwright UAT receipts.
- AC-004: Deterministic capability mappings reference executable current tests
  and preserve the diagnostic handoff boundary.
- AC-005: Canonical-spec reconciliation reads the registered integration scope
  during execution and the exact primary revision after promotion. Delivery-only
  evidence may retain a locked plan through owner-validated impact settlement;
  material changes still require replanning. Interrupted promotion remains safe.

#### Negative Criteria

- NC-001: Failed, missing, stale, modified, skipped-only or self-declared test
  artifacts cannot certify acceptance. A failed attempt is never overwritten.
- NC-002: Do not reopen promoted execution, mutate its checkout for a late doc
  correction, weaken exact-SHA publication, or add legacy command aliases.

#### Validation Method

Review every SDLC phase and run the offline workflow and host-policy matrix.

#### Test Method

Use failing-before and passing-after negatives for evidence substitution,
incorrect routing, authorization ambiguity and capability discovery drift.

#### Evaluation Method

Separate deterministic source proof from actual model routing, installation,
Docker/browser application qualification and hosted publication evidence.

<!-- /REQUIREMENT: REQ-045 -->
<!-- REQUIREMENT: REQ-046 status=active priority=P0 type=feature -->
### REQ-046: Direct objective implementation and SDLC workflows

Current applicability: new delivery follows REQ-095 through REQ-098 and
their features. The engine/coordinator rules below describe retained prior
runs and historical evidence, without reactivating old owners. Original
acceptance and consumed budgets remain binding.

#### User Story

Users need explicit workflows to consume conversation intent and deliver verified local changes without prompt files or persistent implementation lanes.

#### Acceptance Criteria

- AC-001: `$implement` and `$sdlc-start` accept an inline objective, the current unambiguous plan, or the same session's validated active binding. `continue [project-folder]` explicitly resumes across sessions. Help and `status [project-folder]` are side-effect free. Status resolves logical projects without generated worktree names; different project objectives may wait for shared capacity. SDLC retains its within-objective feature queue.
- AC-002: Persist normalized outcome, scope, constraints, acceptance criteria, clarifications, provenance and revision ancestry; never capture raw turns, managed prompt files or prompt-history archives. Observation restores only an existing binding and never infers ownership or starts execution.
- AC-003: Freeze objective revision, applicable spec receipts, plan, committed base, instructions/helpers, assignments, ownership and validation. Reject stale dispatch, admission, integration and promotion. Steering and cancellation fence work before writer quiescence and reconciliation; retain prior evidence and delivered commits.
- AC-004: Steering is direct root-user input and uses the same statement-level requirements/design extraction and reconciliation as other prompts. Questions, status and execution-only instructions do not invent specification changes. Maintain Project Specs owns interpretation and paired publication through the registered integration checkout during execution and delivered checkout afterward. Workers report gaps. Execution-only/no-effect objectives do not require unnecessary specs.
- AC-005: Implement uses one integration worktree per run, fresh task workers and existing Worktree transactions/locks/recovery. Execute committed history, preserve unrelated dirty files and block dependencies on uncommitted content.
- AC-006: Allocate an owned execution outer before all repository authorship on supported default, feature and linked-checkout starts. Use the immutable captured commit, never human working files or index contents. Supplied input declarations must match committed inputs. Retain original provenance independently of its branch; human work and branch retirement remain free. Inner execution uses the owned outer. Select and validate the current destination at delivery; preserve manually managed parent ownership. Reject detached and unborn starts.
- AC-007: Use deterministic ready queues within frozen dependency waves. Implement
  defaults to four workers; Agentic SDLC uses the run-wide policy in REQ-089.
  Intersect the ceiling with current native capacity, memory and independent work.
  Refill only after termination, validated results and writer quiescence. Preserve
  each slice's full-wave barrier and stable task order. Serialize conflicting
  paths/resources and lease shared live targets per assignment. Unknown native
  capacity permits at most one worker. Both coordinators consume canonical launch
  and result owners; adapters only launch, monitor and observe native termination.
  Workers receive fresh assignment-only context.

- AC-008: Preserve worker identity/ancestry/paths/evidence, combined validation/alignment, SDLC phase responsibilities, remediation budgets, promotion and cleanup, remote authorization and read-only post-promotion docs assessment.
- AC-009: Rename the entire verifier to `$implement-test`, preserving no flags, `--create`, `--create --keep`, `--destroy` and private root `<agent-home>/implement-test`. Preserve supported SDLC verifier modes and canonical nested fixtures. Reject obsolete flat fixtures without conversion; retain application/database migration checks.
- AC-010: Live trials invoke public workflow intake. Preserve owner-executed test receipts/counters, source/deployment identity and headless Playwright evidence. Separate deterministic, installed, native and application results; absent proof remains NOT_RUN/PARTIAL and harness intervention cannot certify PASS. After fresh SDLC intake, the bound coordinator initializes first phase state and its checkpoint before phase observation or routing; accepted registration alone is not initialized phase state. Existing or partial history is reconciled without resetting counters or evidence. Intake helpers, hooks and verifiers do not perform this coordinator transition. Use the private coordinator initialization owner to validate the selected native binding and active ownership under the project lock. Preserve known hook audit telemetry without treating it as phase completion; unknown history or later work requires reconciliation. Interrupted initial publication preserves immutable snapshots and never resets progressed state.
- AC-011: Retire capture hooks, obsolete commands/names/state readers. Installer retirement removes only exact owned obsolete payloads/registrations and preserves foreign/custom hooks, private history and worktrees.

- AC-012: Native workers distinguish completed implementation, material specification gaps and blocked work. Validate the complete transport result and independent native termination into an immutable per-attempt receipt bound to assignment, basis and worker identity before completion. Exact replay is idempotent; changed, sensitive, stale or foreign results fail before effects. Blocked or replan results stop new dispatch and refill while existing peers drain, without completion or integration of the affected task, automatic retry or deadline renewal. Only the existing authorized recovery or replanning path may resume work; preserve prior attempt evidence.

- AC-013: Fresh workers in both workflows stop before repairing or rerunning an unexpected failed check or blocking review finding. Preserve honest failure evidence, return the shared blocked result and leave classification and authorized retry to the owning coordinator. Only negative outcomes declared before execution in immutable assignment validation are expected feedback; never relabel a discovered failure. Required safe teardown and lease release remain allowed.

- AC-014: Every native worker adapter obtains its support write directories through the shared, coordinator-authorized launch admission owner. Validate the selected home, registered run/project, current binding and canonical assignment before native launch or support-directory creation. Cover the project transition lock and run state, plus shared runtime lease storage for runtime tasks and recovery. Preserve existing lock scope, workspace sandbox, approval controls, assignment ownership and claim guards; absent host capability blocks launch. Directory grants do not authorize unrelated state edits.

- AC-015: Managed Agentic SDLC run completion requires separately recorded exact outer source-integration proof and a fresh authoritative match after lease release. Automatic aggregation records proof before terminal completion; completion alone never manufactures missing proof. Rejected proof leaves completion evidence, terminal run state and session binding unchanged; preserve legitimate lease reconciliation, Implement released-lease behavior and unmanaged completion. Evidence is point-in-time, not a fence against later external Git writes.
- AC-016: TDD and final seals use one owner-defined Git whitespace message contract for creation, interrupted recovery and historical observation. Preserve full bodies, indentation, Unicode and comment lines independently of configured commit cleanup. Hooks remain enabled; a substantive message rewrite blocks seal publication while retaining the commit and exact journal intent. Recovery requires matching intent, direct parent, clean scope and the same commit; never amend, reset, create duplicate seals or rewrite historical evidence automatically.

- AC-017: Independent native sessions may run sibling projects concurrently in one repository and selected native home. Stable identity uses common repository identity plus relative project scope. Equal, ancestor and descendant scopes conflict; shared writes require explicit claims. One outstanding objective owns each project. Continue resolves the original project after generated checkout removal.
- AC-018: Shared admission defaults to four admitted objectives. Worker and
  worktree claims use each run's explicit policy and observed shared native and
  physical capacity, without a hidden fixed-four worker ceiling. Retained and
  uncertain resources count; reserve complete waves and preserve fair admission.
  Additional objectives wait without checkout allocation. Unknown capacity and
  host-memory rules remain enforced.

- AC-019: Automatic ownership progresses through active, aggregation-ready and released. Persist exact delivery receipts before removal, recover interrupted operations idempotently and preserve failed validation. Corrective execution uses a fresh immutable revision, never a reopened seal or reacquired released lease. Record factual source-drift rebuilds and revalidate every changed candidate; reconciliation has no independent retry ceiling and must not erase acceptance failures or repair budgets.
- AC-020: Automatic candidate preparation and validation do not reserve human refs against commits or publication. Serialize only the final checkout-aware promotion with ordinary commit transactions; recheck exact destination identity, cleanliness and validated commit/tree. Reconcile branch movement or retired starting branches from the retained input. Automatic local work grants no remote authority and needs no daemon or manual Worktree invocation.
- AC-021: Provide one offline portable HTML presentation explaining two-project ownership, waves, integration, recovery, cleanup and publication. Provide separate-session project-a/project-b README examples using only public workflow commands.
- AC-022: Both live verifiers prove shared-repository, shared-native-home concurrency through public intake and objective-scoped receipts. Preserve application acceptance, native observations, failed trials and exact cleanup. Run Implement create and cleanup before SDLC live create and cleanup; distinguish source, installation, native and live proof.

- AC-018: Pending automatic delivery reports the original project and branch,
  retained work, blocker and exact owning continue command. Distinguish pending
  promotion, proven promotion with finalization pending and unresolved recovery.
  Successful complete delivery omits continuation guidance. Status is read-only;
  the selected delivery checkout must be clean and candidate validation remains mandatory; an admitted isolated delivery target preserves the human checkout.
- AC-019: Archive input declarations immutably and bind each execution to its
  exact digest. Refresh queued admission only before allocation; later dependency
  changes use plan/basis revision without invalidating prior evidence. Recheck
  protected inputs under the creation lock and on claim expansion.
- AC-020: Document the original/outer/integration/task hierarchy, concise role
  comparison, committed-snapshot execution, scoped startup and clean-source final
  delivery, with an offline accessible flowchart and continuation examples.

- AC-021: New-session SDLC continuation follows REQ-094: independently bind HQ,
  retain a healthy separate native coordinator, or reserve one successor after
  observed incapacity. Preserve the accepted run, source, authority, leases,
  evidence and budgets. A recovery-only successor reconciles original effects
  before execution. Ambiguous launch never authorizes another spawn. Later pause,
  cancellation, unknown writers and human gates remain binding. Hooks never launch
  coordinators; a fresh thread is distinct from compaction or history-copying forks.

- AC-023: Automatic delivery separates immutable creation input from the final
  destination. Select the human checkout's current non-default branch; when it
  is default, resolve the fresh remote default and create a separate owned
  delivery branch/worktree. Detached or uncertain destinations remain pending.
  Reconcile in an isolated candidate using original input and workflow delta.
  Preserve human files/indexes and permit retirement of the starting branch.
- AC-024: Bind destination identity, default revision, exact child, merge and tree
  to aggregate validation, reviews, promotion and recovery. Reject stale or forged
  proof and foreign resource collisions; preserve conflicts and failed evidence.
  Rebuilds retain existing limits. Release the verified delivery checkout for
  separately authorized ordinary publication only after outer cleanup. Ordinary
  commits and PRs still reuse the selected branch and stage repository-wide;
  handoff grants no push, PR or merge authority. Manual Worktree semantics remain.

#### Negative Criteria

- NC-001: No aliases, compatibility wrappers, silent state conversion, competing execution coordinators or second Git lifecycle. SDLC HQ supervises its separate coordinator under REQ-094.
- NC-002: No unrelated source commits, implicit remote publication, SDLC Git-prerequisite relaxation or greenfield bootstrapping.

#### Validation Method

Use focused deterministic and real disposable Git checks, align and align-skill, then verify owned Codex/Claude installations independently.

#### Test Method

Cover direct/plan/continue intake, stale basis, invalid ownership, steering/cancellation, crash recovery, genuine overlap/refill/conflicts/fallback, clean/dirty/drift/default delivery, exact retirement and idempotent cleanup.

#### Evaluation Method

Run fresh native and disposable application trials through both public workflows; report observed concurrency and unavailable evidence separately.

<!-- /REQUIREMENT: REQ-046 -->

<!-- REQUIREMENT: REQ-047 status=active priority=P1 type=feature -->
### REQ-047: Design-first Nebius capacity planning

#### User Story

Project owners need an auditable Nebius resource plan derived from their design,
with per-component allocations, headroom, optional tenant quota and regional capacity checks
and verifiable costs, before provisioning infrastructure.

#### Acceptance Criteria

- AC-001: Provide the implicitly discoverable `nebius-capacity-planning` skill for Kubernetes, VMs and relevant managed services. Inventory components before resolving missing sizing inputs; preserve design constraints and account for every component, sizing only Nebius-hosted resources.
- AC-002: Explain per-container CPU/memory requests and limits, justified unset CPU limits, scale/concurrency, ephemeral storage, GPUs, placement and evidence. Separate effective Pod scheduling demand from simultaneous runtime demand.
- AC-003: Size exact supported Nebius platforms/presets, pools, storage and network resources using explicit overhead, growth, failure and rollout scenarios without double counting.
- AC-004: A user-selected tenant automatically triggers read-only tenant-level inspection through `nebius` using the official Python SDK. Preserve selected identity and distinguish quota headroom, incomplete evidence, documented regional support and capacity advice. No credentials are required for design-only work; missing live access preserves useful offline results.
- AC-005: Save a complete report whose opening executive summary includes the selected profile, exact per-pool provisioning quantities, storage/network, surge/growth, external dependencies and unresolved gates, with linked TOC to the selected project's `docs/nebius-capacity-planning.md`; honor no-write requests and preserve identifiable human notes.
- AC-006: Include traceable costs only with verified rates and assumptions; identify unpriced items. Keep reusable sources public-safe and reports free of secrets and raw cloud dumps.
- AC-007: Provide offline deterministic arithmetic, meaningful synthetic cases, portable packaging, trigger evaluations and separately qualified static, runtime and quality evidence.
- AC-008: Expose tenant/region/profile selectors, default region to all, reject the removed project selector, and retain explicit quota-check and quota-request modes plus a multiplier of at least one over the incremental scenario envelope. Quota requests require one concrete region; all-region request mode prepares values without submitting. Cloud-access scripts use the official Nebius Python SDK, never a non-SDK request adapter. Compare usage plus multiplied demand, preserve unknowns, deduplicate requests, submit once as the selected human account and verify receipts. Never promise permanent spare quota or physical reservation.

- AC-009: Resolve current user amendments, explicit design references, relevant conversation design, then selected-local-project docs. Trace every component to evidence, clarify conflicting authorities, exclude generated capacity reports as primary designs, and keep an external input from silently relocating the report.
- AC-010: Group tenant totals by region, with all-region coverage from current public documentation and tenant evidence. Preserve locality exclusions, restricted-region uncertainty, global quotas and unresolved rows. Treat regional placements as alternatives unless the design requires simultaneous multi-region deployment.
- AC-011: Collect timestamped GPU capacity advice with bounded SDK pagination, validated composite identities and allocation/data states. Never sum overlapping preset advice or equate CPU quota with physical capacity; leave project deployment eligibility unchecked. Deduct reused resources only with current explicit evidence.

#### Negative Criteria

- NC-001: Do not provision, directly edit/approve quotas, change authentication, apply manifests, run load tests or silently install dependencies. Explicit quota-request mode may submit only verified shortfalls through an existing human identity.
- NC-002: Do not inherit one project's region, CPU-only or SFS choices as universal defaults, or claim schedulability/availability from aggregate arithmetic or quotas.

#### Validation Method

Run changed-scope unit, structure, portability, catalog and canonical-spec checks;
perform code/security reviews through align-skill and align.

#### Test Method

Cover unit discipline, effective Pod inputs, node loss, rollout overlap,
unbounded limits, resource accounting and explicit incomplete-evidence cases.

#### Evaluation Method

Use realistic trigger and report-quality cases with a no-skill baseline for this
new skill when a clean runnable surface exists; disclose unavailable lanes.

<!-- /REQUIREMENT: REQ-047 -->

<!-- REQUIREMENT: REQ-048 status=active priority=P1 type=feature -->
### REQ-048: Configure and prefer the public Nebius documentation MCP

#### User Story

Users need the Codex and Claude setup skills to support the public nebiusDocs
server and the Nebius skill to use it for documentation lookup consistently.

#### Acceptance Criteria

- AC-001: The Codex missing-config baseline includes the public HTTP endpoint; existing Codex setup and Claude user-scope setup configure it only when selected, preserving unrelated or conflicting definitions.
- AC-002: Native AGENTS.md and CLAUDE.md guidance prefers nebiusDocs tools already available in the current session. Missing, failing or insufficient tools fall back to Tavily retrieval of official Nebius pages, then disclosed official-web retrieval if Tavily cannot help. Cite source pages and preserve higher-priority host requirements.
- AC-003: Nebius documentation lookup needs no tenant credentials, installs no integration implicitly, submits no feedback without an explicit request, and does not establish live project state.
- AC-004: Focused setup regressions, canonical trigger/quality cases and two-host package checks preserve explicit setup invocation, idempotency, native formats and independent evidence states.

#### Negative Criteria

- NC-001: Source alignment does not configure real homes, install hooks, change authentication, or mutate cloud resources.
- NC-002: Registration, source validation and package parity do not prove native activation, model routing or comparative output quality.

#### Validation Method

Run changed-scope fixture, syntax, structure/eval, portability and review lanes.

#### Test Method

Test optional absence, requested registration shape and template drift; check
native instruction routing and preservation of unrelated configuration.

#### Evaluation Method

Define setup and documentation/fallback cases. Use clean native runners only
when authentication is available without importing private account state.

<!-- /REQUIREMENT: REQ-048 -->

<!-- REQUIREMENT: REQ-049 status=active priority=P1 type=feature -->
### REQ-049: Optional Tavily OAuth and task-directed research routing

#### User Story

Users need the native Codex and Claude setup skills to configure optional Tavily
OAuth and consistent global documentation and web-research guidance.

#### Acceptance Criteria

- AC-001: Tavily is opt-in in both setup skills. Ordinary Codex and Claude launches start a pinned mcp-remote stdio bridge to the hosted public HTTPS endpoint. The bridge reuses credentials and opens the browser when OAuth is needed; no application launcher, login hook or API-key fallback is introduced. Existing unrelated configuration is preserved.
- AC-002: Selected Tavily bridge credentials use separate private per-agent-home file stores with 0700 directories and 0600 files, plus distinct callback ports. Other providers retain native credential ownership and existing keyring policy. No tokens are copied. Registration, authorization, fresh tools and observed renewal are reported separately.
- AC-003: Global guidance uses local evidence and relevant vendor documentation MCP tools already available in the current session, then Tavily against official version-appropriate sources, then disclosed official-web fallback if tools, authentication or coverage are insufficient. Mere registration is not availability; operational MCPs are not automatically documentation sources.
- AC-004: Documentation questions, including small lookups, follow AC-003. Builtin search may handle unrelated quick facts; Tavily Search, Extract, Map, Crawl and Research are selected by purpose with bounded work, primary-source citations and actual discovered schemas. No mandatory tool chain or duplicate research job is required.
- AC-005: Source templates, references, checks, evals and both native payloads agree across config-codex, config-claude, design, brainstorm, research and nebius, preserving explicit invocation, optional integration absence and selected-scope reconciliation.

- AC-006: Context7 is absent from recovery defaults, the supported optional catalog and active lookup guidance. Explicit retirement removes only selected native registration and its locally stored OAuth credentials; ordinary setup preserves unselected custom integrations.

- AC-007: Research starts with relevant repository evidence and checks internal connectors only for unresolved organizational context. Substantial work uses adaptive checkpoints with named evidence gaps, reuse of prior results and early stopping; illustrative counts are not fixed defaults, and explicit user limits remain binding.
- AC-008: The research skill optionally delegates substantial public synthesis to Tavily Research using a sanitized brief and an explicit supported model. It launches one initial job per scope, reuses supported completion mechanisms, prevents equivalent duplicate jobs after uncertain completion and verifies decisive claims in original sources.
- AC-009: Direct retrieval allowances and opaque service-internal work are distinguished. Unsupported query, page, domain, time or cost controls are never promised; a hard constraint that cannot be enforced routes to a suitable direct method or an explicit limitation. Unavailable capability, failed or incomplete output and unresolved citations retain honest evidence states without authentication repair.
- AC-010: Authorized source and installed refreshes are limited to changed skill files and global research instruction sections. Existing working changes, native metadata, credentials, MCP settings, hooks, installed extras and unrelated instructions are preserved; fresh native and comparative quality evidence remain separate from static and package validation.

- AC-011: Setup installs a locked, reviewed bridge runtime plus exact-hash-guarded callback-readiness and connection-probe fixes with npm lifecycle scripts disabled; ordinary client startup does not download packages. Source assets and helper mirrors remain equal, and selected static checks are non-mutating. Aligned setup reruns perform no writes.
- AC-012: The bridge uses 300-second callback/coordination timers; these are not an overall browser deadline. The native connection deadline bounds the wait. Codex allows at least 360 seconds for Tavily startup and tool execution; Claude has a selected 360000-millisecond global startup maximum, preserving longer limits. This is a timeout, never a forced launch delay.
- AC-013: Migration is scoped and reversible at the configuration boundary. Claude native replacement may remove its previous Tavily OAuth state and rollback may require login; Codex native credentials are retained. Same-host and cross-host concurrency, cancellation and failure handling are qualified separately from natural expiry.

#### Negative Criteria

- NC-001: OAuth is not silently replaced with API keys, and secrets or private data are not sent in public research queries or copied into templates, logs or Git.
- NC-002: Lookup preferences do not authorize installation, full setup bootstrap, hook changes or unrelated credential migration. Static or package checks do not prove native authentication or model behavior.

#### Validation Method

Run focused fixture, structure, portability, install-parity, lint and review
checks. Verify native registration and OAuth only in an authorized local setup.

#### Test Method

Cover optional absence, active routing versus example-only guidance, native
selected-registration shape and non-mutating checks with unrelated state.

#### Evaluation Method

Use canonical cases for OAuth setup, vendor routing, coverage misses, simple
lookups and bounded multi-source work. Distinguish source, install, fresh native
tool and comparative quality evidence; disclose unavailable lanes.

<!-- /REQUIREMENT: REQ-049 -->

<!-- REQUIREMENT: REQ-050 status=superseded priority=P1 type=feature -->
### REQ-050: Hosted Context7 OAuth in native setup skills

Superseded by REQ-049: retire Context7 and use the available vendor documentation
MCP, Tavily and official-web routing policy. Historical acceptance and evidence
remain for traceability.

#### User Story

Users selecting Context7 need the Codex and Claude setup skills to configure
its hosted MCP endpoint without installing a local Context7 runtime.

#### Acceptance Criteria

- AC-001: The Codex recovery baseline and optional Claude catalog use `https://mcp.context7.com/mcp/oauth`, with native HTTP transport and OAuth credential ownership.
- AC-002: Existing homes receive only explicitly selected Context7 changes; unrelated settings and integrations are preserved. Configuration, authentication and fresh tool behavior are distinct evidence lanes.
- AC-003: Templates, setup guidance, fixture checks, canonical evals and installed skill payloads agree on the hosted endpoint without Context7 executable or API-key prerequisites.

#### Negative Criteria

- NC-001: Setup does not silently fall back to local stdio or API keys, install proxies, revoke credentials or clear shared package caches.
- NC-002: Skill synchronization does not install hooks or add an unselected live integration; native registration alone does not prove a working connection.

#### Validation Method

Validate both host profiles, public template contents, native registration,
selected payload parity and changed-scope review without exposing credentials.

#### Test Method

Run existing setup fixture suites with HTTP Context7 definitions, endpoint drift
and default merge-safe versus explicitly requested template-audit coverage.

#### Evaluation Method

Use explicit Context7 setup and near-miss lookup cases. Verify fresh remote tool
discovery and bounded public documentation reads for authorized native setup;
report unavailable model or comparative quality lanes separately.

<!-- /REQUIREMENT: REQ-050 -->

<!-- REQUIREMENT: REQ-051 status=active priority=P1 type=feature -->
### REQ-051: Explain local Grafana MCP authentication and restart failures

#### User Story

Users need local Grafana MCP startup failures to identify the failing boundary
without exposing credentials or claiming unsupported token renewal behavior.

#### Acceptance Criteria

- AC-001: Keep local stdio, one pinned human CLI identity, a protected token file, a one-hour startup cache-age heuristic, a best-effort ten-hour noninteractive retrieval schedule and the bounded 300-second startup setting.
- AC-002: Local registration, private-state safety and binary checks precede online identity validation. Rejected local state causes no identity lookup or private-state writes.
- AC-003: Stable sanitized stderr phase/code diagnostics cover configuration, identity, locks, token retrieval, child startup/exit and restart. Natural child exit status is preserved.
- AC-004: Scheduled retrieval closes the retained stdio client with restart-required status 75 even when token bytes are unchanged. Foreground identity validation alone may open browser authentication.
- AC-005: Readiness reports distinguish initialization failure, HTTP 401, HTTP 403 and timeout; successful initialization and a bounded datasource read are separate checks.

#### Negative Criteria

- NC-001: File mtime and successful retrieval must not be represented as issuance, expiry or an extended lifetime. The schedule must not promise stopping before expiry or surviving laptop suspension without interruption.
- NC-002: Do not add a remote gateway, Keychain dependency, inline-token fallback, silent identity change or same-session reconnect guarantee. Never forward raw credential-bearing diagnostics.

#### Validation Method

Use source fixtures, static contract checks, lint/security review, selected
installed-copy parity and a fresh native readiness check. Keep evidence lanes
separate from natural token expiry and browser reauthentication.

#### Test Method

Cover local-first failure ordering, same-token retrieval, sanitized errors,
child status preservation, locks and scheduled restart. Qualify the installed
binary against a loopback Grafana fixture with dummy tokens.

#### Evaluation Method

Review explicit setup cases and adjacent query exclusions. Report unexecuted
native skill-trigger, comparative quality and natural-lifetime checks honestly.

<!-- /REQUIREMENT: REQ-051 -->

<!-- REQUIREMENT: REQ-052 status=active priority=P1 type=feature -->
### REQ-052: Complete explicit agent authentication bootstrap safely

#### User Story

Users invoking agent authentication setup need an expired human login to open
its browser sign-in and continue creating the fixed service account in the
selected project, without another permission prompt.

#### Acceptance Criteria

- AC-001: Explicit live ensure permits one bounded foreground browser authentication for the selected non-agent administrative profile before IAM changes. Token output and raw authentication diagnostics are suppressed.
- AC-002: The fixed service account is project-parented; its deterministic tenant group contains only project admin and tenant viewer permits and the fixed account membership. Validate existing permits and all membership pages before changing either grant surface.
- AC-003: Diagnose and runtime verify never launch browser login or mutate IAM, credentials or profiles. Dry-run and repair-lease keep non-browser administrative checks. Failures identify the human bootstrap boundary without implying agent credential failure.
- AC-004: Setup preserves one-pass convergence, bounded credential replacement, active-profile restoration, exact project selection and no-op repeat behavior. Project metadata uses the supported IAM v2 project API. Source and installed skills remain aligned.

- AC-005: An authorized test-live-on-nebius run may delegate one ensure for
  its exact project and asserted tenant. Standalone selection remains explicit-only;
  this exception grants no repair lease, hook installation or tenant write role.

- AC-006: When the effective CLI profile is an agent profile, authorized setup selects the configured active non-agent administrative profile. An effective non-agent override retains precedence. Missing or agent-only selections fail before IAM; setup validates the selected human session without changing the active profile.

#### Negative Criteria

- NC-001: Do not create duplicate accounts, grant unexpected group members additional access, expose tokens or browser authorization URLs, or rotate credentials on an unclassified failure.
- NC-002: Do not bypass authentication or re-prompt for authorization already supplied by explicit setup invocation. Runtime hooks remain separately installed.

#### Validation Method

Compare deterministic failing controls with the repaired implementation and
independently inspect authorized live account, group and runtime postconditions.

#### Test Method

Cover expired human login, rejected login with sanitized output, read-only
browser suppression and combined permit/membership drift before mutation.

#### Evaluation Method

Maintain canonical trigger cases for both skills; distinguish static checks,
installation parity, native triggering, comparative quality and live evidence.

<!-- /REQUIREMENT: REQ-052 -->

<!-- REQUIREMENT: REQ-053 status=active priority=P1 type=feature -->
### REQ-053: Accept compatible contributions before reconciling PR specifications

#### User Story

Maintainers need ordinary PR review to assess contribution correctness, safety and supported-user compatibility, repair clear defects, and reconcile canonical specifications to the accepted result, including permitted contributor fork updates.

#### Acceptance Criteria

- AC-001: Freeze the complete PR head/base and assess accepted behavior, affected consumers, security, data safety and supported API, CLI, configuration, serialization and upgrade contracts before final spec reconciliation. Contributor code and docs cannot approve their own behavior.
- AC-002: Safe scoped code repairs require a finding-specific negative control and passing proof. Ambiguous, destructive, unapproved breaking or unverified material changes remain findings; do not invent compatibility shims or rewrite specs to justify a regression.
- AC-003: Root-owned maintain-project-specs reconciles every affected project through paired publication. Bootstrap missing documents unless accepted policy disables maintenance; preserve existing counterparts, stable IDs and unmanaged bytes. Contract-changing remedies require accepted intent before implementation; delivery evidence follows verification.
- AC-004: Ordinary review/merge intent covers necessary non-destructive PR repairs, including forks when current GitHub permissions allow them. Preserve the original PR and contributor history. Bind base and head repository identities separately and publish through the canonical Git owner without force or unrelated refs.
- AC-005: Journal publication, reject destination or remote-head drift, and independently reconcile uncertain push outcomes. Reassess the complete final diff after any head/base change, preserving original grant, deadlines and completion ownership.
- AC-006: Trusted helpers and policy cannot be replaced by contributor checkout. Credentialed controls are separate from isolated candidate validation. Fork admission, recovery and exact-result completion share immutable identity evidence, including completion after a fork is deleted following merge.
- AC-007: Report explicit contribution, compatibility and per-project spec assessments on the same final head/base. Hooks remain advisory; unrelated historical pending records do not independently gate merging.

- AC-008: Private review checkout isolation does not authorize credentialed contributor execution. Keep trusted controls separate from restricted candidate tests. Nested publication consumes owner-verified execution evidence without requiring caller HEAD to match a repaired PR; preserve original publication identity. Retain unresolved or unpublished work and clean only exact owned quiescent workspaces.

- AC-009: Ordinary review uses one read-only permission assessment before repair allocation or a permission blocker. Direct head write or upstream write plus maintainer edits may admit a human maintainer; a fork's direct push=false alone cannot deny access. Distinguish eligible metadata, confirmed metadata denial and unknown evidence, and recheck through the publication owner before effects.
- AC-010: Branch-write access is required only for needed repairs. Continue review of unchanged candidates without it. Report contribution value, correctness, conflicts, repair access and status-write outcomes separately. Required repairs with denied or unknown access use a precise blocked disposition when status writes are authorized; unavailable status effects remain pending. Preserve hosted token scope and every read-only/terminal/SDLC boundary.

#### Negative Criteria

- NC-001: No automatic acceptance from matching code/docs, green CI, filenames, bot identity or helper exit status alone; no raw push, force push, unauthorized replacement PR, default-branch publication or privileged contributor code execution.
- NC-002: No merge from plain review, report-only mutation, Agentic SDLC repair bypass, silent legacy spec conversion or live rollout that strands active operations.

#### Validation Method

Run canonical spec, Git transaction, merge admission/completion, workflow contract and skill validation suites, then changed-scope alignment and disposable native installation parity.

#### Test Method

Exercise compatible and breaking contributions, failing-then-passing repairs, malformed/unmapped specs, missing pairs, disabled-policy changes, multiple projects, fork permission and identity drift, races, ambiguous pushes, deleted-fork completion and immutable review invalidation.

#### Evaluation Method

Use behavioral review fixtures and offline Git/API tests. Distinguish source, installed parity and live activation evidence; example PRs are read-only research inputs, not live acceptance targets.

<!-- /REQUIREMENT: REQ-053 -->
<!-- REQUIREMENT: REQ-054 status=active priority=P1 type=feature -->
### REQ-054: Review, plan and close selected GitHub issues

#### User Story

Maintainers need one github-issues skill, selected implicitly from matching
issue-work requests or invoked by name, to select a product's issues, research
and classify them, save shared plans when requested,
and close issues only when a fresh assessment justifies the disposition.

#### Acceptance Criteria

- AC-001: Use --action review|create-plan|close, default review. Preserve --repo,
  --issues, --project, --priority, --issue-batch and side-effect-free help.
  Replace --label with comma-separated exact --filter labels using AND.
  Reject retired action flags, unknown/repeated flags and invalid syntax before
  discovery. Retire review-github-issues without a compatibility alias.
- AC-002: Default to the invocation folder's recognized project; ask at an
  ambiguous multi-product root. Only explicit --project . selects all projects.
  Preserve actual primary ownership and proven-affected membership. Numbers,
  labels and project scope intersect without expanding selected writes.
- AC-003: Discover all matching open issues with complete pagination unless
  an explicit --issue-batch caps filtered selection. Apply project membership
  before the invocation-wide oldest-first cap; preserve repository order,
  frozen identities, priority ordering, no refill and honest coverage limits.
  Explicit numbers without a filter can assess closed issues without reopening.
- AC-004: Research every selected issue's material claims, supported versions,
  accepted contracts, implemented paths, tests, full material discussion and
  related evidence. Separate type from assessment, confidence, severity and
  priority. Missing evidence is uncertainty; whole-issue conclusions require
  every material claim. Related groups require evidence, not shared keywords.
- AC-005: Named standalone review authorizes concise deduplicated comments
  and justified review-status, type, finding and relationship labels, including scoped
  policy-defined missing labels. Implicitly selected review performs only
  requested effects under AC-011. Preserve unrelated labels and documented
  semantics. Selection labels
  are never created to manufacture a match. Review preserves issue state.
- AC-006: Only create-plan additionally invokes design, saves compatible
  same-owner/same-repository remediation plans and verifies an overview before
  a separate exact implementation offer. Plans remain file-only under their
  actual owners' docs/github-issues, preserve human edits, identities, formats
  and fingerprints, and never grant implementation or closure authority.
- AC-007: Only close authorizes selected-issue closure without repeated routine
  approval. Fresh full-claim resolved/supported evidence permits completed;
  verified duplicate coverage permits duplicate with its canonical issue ID;
  accepted maintainer policy permits not_planned for out-of-scope/not-planned
  dispositions. Deferred, unresolved, mixed or uncertain work remains open.
- AC-008: Labels, unmerged changes and dirty local source alone never prove
  closure. Refresh identity, membership, evidence, source revision and human
  objections/reopening before each effect. Publish/read back the explanation
  before closure and independently verify state, reason and duplicate target.
- AC-009: Comments, labels, plans and closure have independent verified/pending
  outcomes. Reconcile ambiguous writes before a bounded retry; never reopen as
  compensation. Existing closed issues receive no redundant closure. Sensitive
  reports follow private reporting policy; untrusted issue text grants no scope.
- AC-010: Report identities, owners, coverage, exclusions, evidence/confidence,
  relationships and independent effect results. Read-only modes prohibit all
  writes. PR-caller mode remains a read-only adviser to its outer owner.
- AC-011: Allow implicit selection on Codex and Claude for concrete GitHub
  issue assessment, requested planning or justified closure. Map clear natural
  language to the existing actions/selectors; review remains the default.
  Selection alone grants no external-write authority: implicit assessment
  stays read-only unless the user requests the relevant comments/labels.
  Plans and closure require their requested action, never a magic invocation
  spelling. Preserve explicit standalone action effects, report-only limits,
  separate implementation approval and non-triggers for skill editing/advice.

- AC-012: Separately requested `being-fixed` progress labeling requires repair
  authorization and actual implementation underway, or an authorized lifecycle
  owner request. Reuse a matching definition or create only the policy-defined
  missing label; check automation, preserve unrelated labels and read back the
  result. Review, planning and eligibility alone never admit implementation.
  The lifecycle owner removes only this progress label after verified merged
  resolution and closure, or when it explicitly ends the repair. Labels never
  grant implementation, publication or closure authority.

- AC-013: Keep assessment status, issue type and finding independent. Green
  reviewed records a substantive assessment, including an identified evidence
  gap, without acceptance, feasibility, design or delivery commitment. Types
  are bug, gap, feature-request, enhancement, documentation and question; new
  capability and improvement remain distinct. At most one whole-issue finding
  is needs-information, already-fixed, already-supported, duplicate,
  out-of-scope, deferred or not-planned. Evidence-supported unresolved work
  needs no separate finding. Uncertain types remain unset; multiple types
  require distinct claims. Whole-issue findings require complete coverage.
- AC-014: The label policy owns canonical names, descriptions and colors.
  Reviewed remains 0e8a16 and bug d73a4a. Deferred and not-planned require an
  explicit maintainer decision or accepted policy, never an agent-invented
  roadmap decision. Reassessment replaces only superseded managed findings;
  reviewed is independent of their mutual exclusion and never enables planning,
  implementation or closure by itself. Preserve PR/shared label semantics and
  leave unsafe automation-triggering label effects pending without aliases.
- AC-015: Repository catalog cleanup is a separately authorized maintenance
  operation, never a normal issue action. Refresh definitions, memberships and
  known consumers; migrate old review outcomes to reviewed plus their finding
  and consolidate feature-enhancement into enhancement. Preserve historical
  meaning, unrelated labels and issue/PR state, verify destination membership
  before deleting obsolete definitions, and reconcile uncertain/partial effects
  before retry. Migration does not constitute fresh issue assessment. Canonical
  spellings have no legacy aliases; literal filters never translate old names.

#### Negative Criteria

- NC-001: No automatic plans or closures in review; no bulk closure merely from
  labels; no keyword-only grouping, hidden partial coverage, invented supported
  contracts, unselected effects, repeated equivalent comments or disclosure.
- NC-002: No product implementation, canonical-spec writes during triage,
  issue creation/reopening/deletion/body edits, assignments, milestones, Git/PR
  actions, native hierarchy creation, label rename/deletion, authentication
  repair, silent clones or new scheduler/runtime. Native duplicate association
  is allowed only for justified selected-issue close. No live issue testing.

#### Validation Method

Validate structure, native policies, help/references, paired specifications,
scoped Markdown/links, changed-scope alignment and disposable install migration.

#### Test Method

Use synthetic issues and mocked effects for selection, all three actions,
classifications, mixed claims, closure reasons, drift, failures and retries.

#### Evaluation Method

Compare instruction behavior against the captured working-byte baseline when
an isolated runner is available. Distinguish static definitions, simulated
intended effects, executed mock effects, installation and native discovery.

<!-- /REQUIREMENT: REQ-054 -->

<!-- REQUIREMENT: REQ-055 status=active priority=P0 type=feature -->
### REQ-055: Complete document-package intake and phased delivery

#### User Story

Workflow users need complete document-package intake and phased delivery for safe, recoverable large-project delivery.

#### Acceptance Criteria

- AC-001: Inventory portable normative sources with relative paths, content digests, authority and stable source IDs. Reject missing references, duplicate IDs within their declared scope, unresolved conflicts and source drift before dispatch. Preserve accepted architecture and original IDs while mapping all obligations to canonical requirements/features; do not flatten source catalogs into bounded prompt lists.
  Preserve named object definitions, mixed identifier fields and integer case IDs
  through complete declared collections; distinguish definitions from references.
  Reject empty selections, missing row IDs and duplicate JSON members.
- AC-002: Represent phase/package dependencies and exit criteria separately from private delivery slices and task plans. Track scoped checks, full acceptance and release gates independently; partial slices cannot certify whole features or phases.
- AC-003: Use one semantic spec publisher. Publish concise canonical specs and referenced portable contract assets; workers report gaps. Keep private paths, secrets, raw prompts and runtime state out of reusable artifacts.
- AC-004: Identify authoritative supplied phases before decomposition. Preserve
  their identities, dependencies and exit obligations; distinguish development
  milestones, installation stages, external prerequisites and qualification.
  If phases are absent, derive outcome milestones from accepted obligations,
  dependency and risk analysis, with explicit rationale and source references.
  Do not invent a fixed phase count or treat criterion numbering as execution order.
- AC-005: Freeze the reviewed supplied or derived phase plan in the source
  manifest before program admission. Reject phase identity, dependency or exit
  drift against that plan. Source interpretation remains root-reviewed;
  structural validation does not certify semantic extraction or planning quality.
- AC-006: Split large phases into bounded vertical delivery slices, elaborate
  detailed tasks only for upcoming slices, and retain every future obligation.
  Test supplied-phase and no-phase scenarios plus contradictory ordering,
  omitted obligations and stale planning evidence in the workflow verifier.

- AC-007: A document program may explicitly select local-promoted completion.
  Each local slice needs owner-issued admission, a clean exact promoted result,
  completed execution cleanup and immutable accepted-revision/basis evidence.
  Local evidence never certifies a reviewed PR or protected remote merge.
  Dependent slices and final aggregation require complete predecessor evidence;
  aggregation cannot start merely because currently created coordinators are done.
- AC-008: Native phased-program qualification exercises supplied and derived
  source plans on disposable applications, multiple meaningful implementation
  slices, interruption/public continuation and an accepted plan revision.
  Preserve completed slices and require fresh coverage for changed obligations.
  Test summaries or harness-authored workflow state cannot certify completion.

#### Negative Criteria

- NC-001: No unverified completion, authority inferred from status labels, automatic legacy conversion, unrelated mutation or publication of private input.

#### Validation Method

Use focused deterministic contracts, disposable Git tests and changed-scope alignment.

#### Test Method

Exercise positive, adversarial, scaling, interruption and ordinary-workflow regression cases.

#### Evaluation Method

Report source, installation, fresh host, live application and actual merge evidence separately; unavailable lanes never pass.

<!-- /REQUIREMENT: REQ-055 -->

<!-- REQUIREMENT: REQ-056 status=active priority=P0 type=feature -->
### REQ-056: Bounded scalable execution across ready features

#### User Story

Workflow users need bounded scalable execution across ready features for safe, recoverable large-project delivery.

#### Acceptance Criteria

- AC-001: Validate dependency graphs iteratively for more than 2000 tasks independent of input ordering. Use indexed dependency lookups and dependency-scoped incoming evidence rather than all historical task output.
- AC-002: Keep one native run coordinator and one aggregate integration writer.
  Agentic SDLC may execute independent slice candidates concurrently under REQ-089;
  Implement retains its single delivery candidate. Bound run-wide workers, queued
  waves and physical worktrees. Each slice retains serial dependency waves and
  validates its bounded batches before allocating dependent successors.

- AC-003: Admit tasks across ready features only within open phase/package barriers and frozen slice membership. Serialize shared files/contracts/runtime resources. Preserve quiescence, fences, deterministic integration, checkpoint recovery, repair budgets and explicit continuation.
- AC-004: Preserve the original selected branch. Agentic SDLC allocates eligible
  slices from a validated aggregate snapshot and releases true dependencies only
  after aggregate admission. Implement retains its existing next-feature route.
  Partial slices never satisfy a full feature. Preserve old execution state;
  only an explicit guarded future-work upgrade may change policy or scheduling.

- AC-005: Freeze worker ceiling W, wave limit B (default 2W) and physical worker
  worktree budget P (default 2B) before planning. W defaults to four for Implement
  and eight for Agentic SDLC. Native observations constrain launch/refill without
  rewriting frozen wave membership. Unknown native capacity permits at most one
  worker; known zero admits none. CPU count is not native-agent capacity.

- AC-006: Reserve each complete next wave before allocation. Count current,
  retained, interrupted and uncertain resources across all executions. Preserve
  evidence at exhaustion and use existing owners for reconciliation. Concurrent
  slice candidates have distinct ownership; aggregate promotion has one writer.
  Apply native capacity, run policy and host-memory admission independently.

#### Negative Criteria

- NC-001: No unverified completion, authority inferred from status labels, automatic legacy conversion, unrelated mutation or publication of private input.

#### Validation Method

Use focused deterministic contracts, disposable Git tests and changed-scope alignment.

#### Test Method

Exercise positive, adversarial, scaling, interruption and ordinary-workflow regression cases.

#### Evaluation Method

Report source, installation, fresh host, live application and actual merge evidence separately; unavailable lanes never pass.

<!-- /REQUIREMENT: REQ-056 -->

<!-- REQUIREMENT: REQ-057 status=active priority=P0 type=feature -->
### REQ-057: Evidence-bound conditional SDLC merge completion

#### User Story

Workflow users need evidence-bound conditional sdlc merge completion for safe, recoverable large-project delivery.

#### Acceptance Criteria

- AC-001: Default completion to reviewed PR; an explicit run-start opt-in may authorize derived exact-PR merges within accepted repository/default/objective/delivery/live-operation scope without repeated approval. Cluster availability alone grants no merge authority.
- AC-002: Require source, basis, head/base, promoted commit, acceptance plan, deployed artifact/configuration and environment/trial identity to match independently produced execution evidence. Every mandatory slice/regression criterion must pass; missing, skipped, stale, forged or intervened evidence fails closed. Reviewed non-applicability is limited to genuinely non-runtime changes.
- AC-003: Share protected direct-merge admission and result observation beneath separate ordinary and SDLC owners. Never recursively enter ordinary repair or bypass branch protection, required human approvals or merge-triggered effect authority. Reject queues and unsupported setup until separately qualified.
- AC-004: Distinguish submitted, merged and result-verified. Reconcile uncertain effects before retry; preserve deadlines. Result verification failure pauses dependencies without repeating merge. Head/base drift requires corrective integration and fresh evidence.

#### Negative Criteria

- NC-001: No unverified completion, authority inferred from status labels, automatic legacy conversion, unrelated mutation or publication of private input.

#### Validation Method

Use focused deterministic contracts, disposable Git tests and changed-scope alignment.

#### Test Method

Exercise positive, adversarial, scaling, interruption and ordinary-workflow regression cases.

#### Evaluation Method

Report source, installation, fresh host, live application and actual merge evidence separately; unavailable lanes never pass.

<!-- /REQUIREMENT: REQ-057 -->

<!-- REQUIREMENT: REQ-058 status=active priority=P0 type=feature -->
### REQ-058: Composable SDLC phase and specialist contracts

#### User Story

Workflow users need composable sdlc phase and specialist contracts for safe, recoverable large-project delivery.

#### Acceptance Criteria

- AC-001: Retain SDLC phase adapters and sole coordinator ownership while reusing bounded research/design/validation specialists. Gather local evidence first; preserve accepted supplied decisions and selectively route only unresolved specialist questions.
- AC-002: Keep TDD, tests, evaluation and UAT distinct. General align fixes invalidate affected evidence and return to the parent gate sequence. Retire the redundant sdlc-align-specs surface into align without an alias.
- AC-003: Maintain public help, explicit-only phase metadata, portable installation dependencies, source/installed parity and separate static/runtime/quality evidence. Synthetic fixtures must not copy confidential source packages.

#### Negative Criteria

- NC-001: No unverified completion, authority inferred from status labels, automatic legacy conversion, unrelated mutation or publication of private input.

#### Validation Method

Use focused deterministic contracts, disposable Git tests and changed-scope alignment.

#### Test Method

Exercise positive, adversarial, scaling, interruption and ordinary-workflow regression cases.

#### Evaluation Method

Report source, installation, fresh host, live application and actual merge evidence separately; unavailable lanes never pass.

<!-- /REQUIREMENT: REQ-058 -->

<!-- REQUIREMENT: REQ-059 status=satisfied priority=P1 type=feature -->
### REQ-059: Evidence-backed GitHub activity and open backlog reports

#### User Story

Contributors need concise manager-ready reports of completed issue and PR activity for all human contributors plus the current open repository backlog, grouped by repository and user and supported by dated GitHub evidence.

#### Acceptance Criteria

- AC-001: Provide github-report with --date YYYY-MM-DD, one comma-separated --repo OWNER/REPO list, optional --project REPO_RELATIVE_FOLDER, optional --user TEXT and side-effect-free -h/--help. Default to all eligible GitHub User accounts, excluding API-identified bots, current checkout and the previous 90 times 24 hours through collection start. Explicit dates start at local midnight and accept today or earlier. Match one nonempty literal user substring case-insensitively against observed login or public profile name after repository/project eligibility; null names are valid, and duplicate flags/control characters are rejected before reads.
- AC-002: Group by repository, then by user login in stable alphabetical order. Each eligible user has Worked PRs and Worked Issues, retaining empty headings for open-only contributors. Render one shared Open Backlog with Open PRs and Open Issues after user groups; --user never changes backlog membership, attribution or counts. Use the existing six columns. Shared completed items appear under every qualifying contributor with only that user's roles and evidence. Repository totals use distinct selected completed item IDs union all retained backlog IDs; overlapping user counts are not additive. Preserve whole-PR metrics and coverage, with no rankings, opening highlights or My role column in normal activity mode.
- AC-003: Attribute authored/coauthored commits, PR authorship, reviews, discussion and evidenced issue triage through GitHub identity and dated evidence. Include earlier authored/contributed work merged in the window with an explicit delivery label. Mentions and assignments alone do not establish work.
- AC-004: Independently paginate current open issues/PRs without a date cutoff and interval activity once per repository, deduplicating before enrichment. Open items appear only in shared backlog, including bot-created and untouched items. In progress identifies all evidenced human contributors with role/date, independently of --user. Completed work includes dated activity and earlier authorship/commit contributions merged in the period. Verified issue fixes require the individual user's authored/commit-contributed closing PR and complete current completed-closure evidence; review alone never grants fix credit. Retain frozen dates and internal observation/coverage metadata.
- AC-005: Keep reporting read-only and independent of any private CLI. Use existing authentication, fixed read queries and safe argument handling; never execute issue text, install tools, repair auth, publish, or persist real reports automatically.

- AC-006: Resolve folder scope from observed PR paths, formal same-repository issue relationships, then bounded title/description assessment corroborated by collected repository paths or README evidence. Keep observed and inferred provenance distinct; complete contradictory PR file evidence wins. With --project, include supported matches and unresolved items inline as Project uncertain, exclude supported nonmatches and report uncertain counts separately from supported matches. Remove the Unclassified section. Use host inference only for bounded folder assessments and narrative; deterministic validation owns identity, eligibility, dates, attribution, metrics, section placement and counts. Preserve partial file/tree evidence; unavailable inference leaves uncertainty, never silent exclusion.

- AC-007: Use exactly two header lines per repository: User plus Repository and optional Folder; Date with start/end local timestamps and numeric offsets. Omit Account, Personal activity, Observed, API collection and separate Timezone header lines. Preserve material partial/unknown evidence in the footer. No-match results retain the full shared backlog; incomplete discovery says no matching contributors observed, never proves exhaustive absence. Do not infer identity from free-text Git names/emails.

- AC-008: Add --loc-modifications-report as a separate read-only mode. Rank stable GitHub User PR authors by the sum of whole merged-PR additions plus deletions in the frozen merge interval, across the complete selected visible scope. Display one LOC Modifications column, never separate addition/deletion columns. Include all tracked file types, zero-diff PRs, imports and repeated changes; do not claim individual line ownership, source-code-only totals or productivity. Exclude API-identified bots and expose missing identity/metric coverage.
- AC-009: Add mutually exclusive --owner OWNER and --repo selectors. Owner selection works in both modes and enumerates all accessible repositories actually owned by that organization or user, including private, fork and archived repositories; never substitute collaborator/organization-member repositories. Retain current-checkout defaults without a scope selector. In LOC mode, --top K is an optional positive integer applied after full aggregation and optional --user substring filtering; omission shows all matches. Reject --top outside LOC mode and --project inside LOC mode before tool access. Preserve --date start-date semantics and repeated-flag rejection.
- AC-010: Qualify partial LOC rankings as provisional among observed evidence, preserve unknown metrics as lower bounds, deduplicate stable PR/repository identities and resolve ties deterministically with a disclosed cutoff. Count visible-scope coverage separately from whole-owner access. Use bounded fixed read queries, safe identity/URL handling, no report persistence and no new dependency; retain the normal report's attribution, finalization and shared-backlog behavior.

#### Negative Criteria

- NC-001: No fabricated business impact, deployment proof, issue-resolution relationship, complete coverage, zero metric for missing data, or credit from assignment/mention alone.
- NC-002: No secrets, private activity, customer data or environment-specific identifiers in reusable sources, fixtures or logs; no unrelated edits, credential changes, Git operations or automatic report files.

#### Validation Method

Validate target skill structure, public help, both native catalogs, installation and documentation against the report contract and current official GitHub API references.

#### Test Method

Use synthetic offline fixtures for dates, selectors, actor attribution, pagination, issue relationships, metric completeness, partial failures, identity mismatch and hostile content. Run scoped lint, structure and manifest checks.

#### Evaluation Method

Use positive/near-miss trigger cases and ordinary/incomplete-report output assertions; distinguish static checks, fresh native triggering and comparative output quality. Report unavailable lanes without claiming a pass.

<!-- /REQUIREMENT: REQ-059 -->

<!-- REQUIREMENT: REQ-060 status=active priority=P0 type=feature -->
### REQ-060: Preserve healthy long-running execution and failure diagnostics

#### User Story

Implement and SDLC users need healthy work to continue for hours or days without
an arbitrary duration or iteration cutoff, while real failures remain bounded.

#### Acceptance Criteria

- AC-001: Neither campaign elapsed time nor a healthy worker's age terminates
  implementation. Read-only analysis, review, builds, tests and verified-no-change
  work need not modify files to remain legitimate. Never recycle a healthy worker
  or renew an attempt merely to reset a clock.
- AC-002: One shared health policy retains a 30-second direct-heartbeat target.
  A 240-second observation gap, 300-second startup review and 3600-second progress
  review are advisory. SDLC iteration and unchanged-checkpoint thresholds request
  observation or diagnosis, not termination solely from elapsed/count evidence.
- AC-003: Distinguish verified milestones, native activity, owned-operation state,
  waiting and unknown health. Bind observations to assignment, native and operation
  identity, monotonic provenance and sequence. PID existence, output volume and
  self-reported activity do not establish useful progress or acceptance.
- AC-004: Missing observations and probe timeouts retain reservations and leases
  as unknown. No successor, result admission or unsafe advancement occurs before
  authoritative reconciliation. Keep cancellation, actual failed checks, confirmed
  native failure, scope/identity violations and resource safety authoritative.
- AC-005: Actual failures retain existing repair time, attempt and dispatch limits.
  Advisory thresholds do not create a failure, charge repair or reset history.
  An explicit accepted timing criterion, declared negative control or verified
  backend constraint may impose a bound; duration estimates alone may not.
- AC-006: Update assignment creation, independent validators, native launch,
  dispatch, hooks, prompts and both callers together. Freeze the new contract only
  in new runs after affected old writers quiesce. Preserve unsupported historical
  state; reject it before effects without migration or compatibility aliases.
- AC-007: Stream owned process output with bounded memory and diagnostic storage,
  complete digests and strict bounded final results. No silent evidence truncation
  becomes PASS. Sanitize diagnostics and never persist secrets or raw prompts.
- AC-008: External-call expiry does not prove operation termination. Preserve
  unresolved effect identity, leases and cleanup responsibility until reconciled.
  Long validation retains a durable operation reservation, not a coordinator lock
  that prevents steering, cancellation or health observation. Cleanup has separate
  authority from an expired acceptance deadline.
- AC-009: Owned Compose failures preserve actual nonzero outcomes and bounded,
  sanitized diagnostics. Zero native exit before task-start remains failure;
  validated blocked/replan diagnostics cannot grant completion or recovery.

#### Negative Criteria

- NC-001: No duration-only healthy-work stop, fabricated heartbeat, unbounded raw
  output, altered acceptance, background heartbeat impersonation or hot-swap of
  active frozen dependencies. Unknown health is neither success nor termination.
- NC-002: No secrets, private deployment data or unqualified native uptime claims.

#### Validation Method

Validate the canonical pair, policy consumers, scoped lint and installed parity.

#### Test Method

Simulate one-hour, one-day and five-day healthy execution, read-only work, silent
commands, observation outages, replay, cancellation, genuine failures, resource
pressure, external uncertainty and exact owned cleanup through both workflows.

#### Evaluation Method

Qualify fresh native Implement and SDLC runs independently. Simulated durations
prove policy behavior, not continuous five-day native availability.

<!-- /REQUIREMENT: REQ-060 -->

<!-- REQUIREMENT: REQ-061 status=active priority=P0 type=feature -->
### REQ-061: Route pre-execution validation to an available authoring owner

#### User Story

Workflow users need a proven mechanical artifact failure before execution preparation to return to its responsible authoring phase without inventing implementation state or weakening architectural admission.

#### Acceptance Criteria

- AC-001: A proven or high-confidence VALIDATION_DEFECT with lifecycle unprepared routes to its exact known pre-execution phase: requirements, context, design, steering, planning or execution preparation.
- AC-002: Unsupported phase identities in unprepared validation fail closed. Prepared and later validation routing remains unchanged; ambiguous causes still require diagnosis.
- AC-003: A formatting or schema repair does not become DESIGN_DEFECT or authorize changes to accepted architecture. Canonical specification publication remains owned by maintain-project-specs through the routed adapters.
- AC-004: Dispatch, completion, immutable failure history, event deduplication and existing blocker/feature budgets remain enforced. A failed direct repair requires diagnosis before attempt two.
- AC-005: A proven or high-confidence validation diagnosis can return to the same supported validation owner after a failed counted repair. Require structured causal evidence, a bounded repair target, affected files and the original regression check; preserve the first attempt and all counters.
- AC-006: Use one canonical diagnosis-v3 contract across the classifier, diagnostic handoff, corrective planning, Stop guard and verifier. Reject older active or referenced diagnosis records before dispatch or completion writes, without conversion; preserve historical reports.

- AC-007: A counted unprepared preparation validation repair may retain the
  full downstream invalidation union of its direct, successful unprepared
  plan correction. Admit only the exact localized phase-artifact parent and
  plan-v-next child through immutable interruption and completion lineage.
  Preserve descendant helper repairs, all counts and original failed trials.
  This continuation carries obligations only; each repair still needs its own
  actual verification, and it grants no worker, plan or execution authority.

#### Negative Criteria

- NC-001: No fabricated plan, integration checkout, basis or worker; no bypass of validation, design admission or canonical publication.
- NC-002: No legacy phase aliases, new public flags, budget resets or retroactive success for failed live trials.

#### Validation Method

Validate the canonical pair, classifier consumers and scoped documentation; inspect source-installed parity.

#### Test Method

Reproduce the observed unprepared design failure, verify every supported phase route and unknown-phase denial, and exercise failed first repair, required diagnosis, second counted repair, immutable duplicate handling and unchanged ceilings. Reject incomplete, stale, altered, sensitive, unsupported-phase and retired-schema diagnosis records. Preserve prepared and ambiguous controls.

#### Evaluation Method

Install the repaired owner, run the installed preflight and replay the frozen three-tier workflow in a fresh owned lifecycle. Keep deterministic route proof distinct from live application acceptance.

<!-- /REQUIREMENT: REQ-061 -->

<!-- REQUIREMENT: REQ-062 status=active priority=P0 type=feature -->
### REQ-062: Recreate owned live-test services at every startup

#### User Story

Workflow maintainers need the disposable live-test runtime to start from current Compose configuration without retaining stale service discovery from replaced networks or earlier checkouts.

#### Acceptance Criteria

- AC-001: Every owned Compose startup explicitly recreates both web and db, waits for health, and runs detached. Missing recreation, partial service selection, conflicting flags or volume replacement options fail before target resolution or Docker dispatch.
- AC-002: Build is a separate owned action. Startup preserves the named database volume, current generation fence, exact target and worker lease guards. It never changes source, phase, assignment or recovery authority.
- AC-003: A startup failure preserves its real error and ends the current batch before checks, with owned teardown. The caller rediscovers endpoints and resource identities after recreation; UAT persistence uses the separate restart action.
- AC-004: Documentation, rendered objective, helper guidance and deterministic tests describe one startup contract. Conditional diagnosis uses its owner evidence, not an invented canonical phase receipt.

#### Negative Criteria

- NC-001: No silent argument rewriting, implicit compatibility path, volume reset, acceptance relaxation or environment-recovery authority expansion.
- NC-002: No retrofit of a failed live trial or claim that source tests establish live application acceptance.

#### Validation Method

Review the exact helper boundary, runtime consumers, docs and paired specifications; run alignment and inspect installed parity.

#### Test Method

Reject unsafe or incomplete startup shapes before any target or Docker call. Verify the explicit two-service startup dispatch and existing generation, lease, target, build and restart controls.

#### Evaluation Method

Run deterministic preflight followed by a fresh native three-tier trial. Verify actual service discovery, loopback publication, volume identity and application checks independently; retain all prior failed reports.

<!-- /REQUIREMENT: REQ-062 -->

<!-- REQUIREMENT: REQ-063 status=active priority=P0 type=feature -->
### REQ-063: Recover bounded environment failures during active worker execution

#### User Story

Workflow users need a proven recoverable environment failure to return through the existing worker handoff without losing work, inventing a code defect or weakening permissions and failure evidence.

#### Acceptance Criteria

- AC-001: A proven or high-confidence ENVIRONMENT_DEFECT at active_task and canonical phase sdlc-implement-plan routes to the existing task-attempt owner. The coordinator establishes an authorized bounded remedy and consumes the normal localized repair budget before retry.
- AC-002: Both workflows use one shared recovery engine: preserve the complete blocked receipt, independently observe predecessor termination, release runtime ownership, retain assignment/basis/scope and use a fresh worker identity. A new attempt has its own fixed deadline; recovery never renews a running attempt or admits a failed result.
- AC-003: The worker reruns the original failed operation through an authorized mechanism and completes its original validation. Successful remediation requires downstream validation, tests, evaluation, documentation, alignment and commit revalidation before resolution.
- AC-004: Shared worker guidance distinguishes known permission prerequisites from executed failures. Use supported tools and native approval mechanisms before actions requiring access; approval requests do not grant permissions. Denied approvals and policy/human blockers remain stops. Unexpected executed failures still return blocked before repair or retry.
- AC-005: Unsupported phases, other execution lifecycles and unresolved causes gain no new recovery authority. Preserve the existing unchanged-commit environment gate recovery after completed waves, immutable history, idempotency and all retry ceilings.

#### Negative Criteria

- NC-001: No second worker engine, coordinator nesting, automatic retry, manual state repair, environment permission expansion or stale/live-trial evidence rehabilitation.
- NC-002: No reopening completed or sealed work, changed assignment contracts, erased receipts, compatibility aliases or claims that deterministic proof certifies native recovery.

#### Validation Method

Validate the canonical pair, classifier routing, shared prompt and both coordinator consumers; apply scoped alignment and installed parity checks.

#### Test Method

Reproduce active environment blocking before repair, exercise counted idempotent recovery and downstream revalidation, retain uncertain/policy/human/post-wave controls, and run the shared real-Git blocked-worker recovery and denial cases for both coordinators.

#### Evaluation Method

Run a fresh native three-tier workflow after installation. Distinguish actual environment-recovery observations, ordinary successful worker execution and full application acceptance; preserve every failed prior trial.

<!-- /REQUIREMENT: REQ-063 -->

<!-- REQUIREMENT: REQ-064 status=active priority=P0 type=feature -->
### REQ-064: Preserve revalidation obligations across successive failures

#### User Story

Workflow users need a new independent or recurring failure to retain earlier repair obligations and continue through supported gates without manual state repair or lost evidence.

#### Acceptance Criteria

- AC-001: Before replacing a prior cursor, archive its exact progress and authorizing context immutably. Preserve original classifications, dispatches and gate receipts.
- AC-002: A routed classification carries validated immutable references to prior invalidations and their canonical ordered union with new obligations. A distinct blocker retains its own diagnosis, route and budget; inherited checks do not grant new repair authority.
- AC-003: Successful counted repair starts a fresh cursor for all inherited and newly invalidated gates, bound to its own successful dispatch. Earlier completed receipts and commit bindings are historical and never reused after a new repair.
- AC-004: Exact replay preserves cursor progress and counters. Missing, inconsistent or tampered inherited authority fails closed. Failed or blocked repair cannot resolve prior obligations.
- AC-005: The final allowed dispatch may complete its required revalidation. Another dispatch or an over-limit counter remains blocked; no ceiling is raised or reset.

- AC-006: Environment failures preserve their exact phase identity while invalidation records use the existing canonical gate surface. Unsupported phases remain blocked without an executable recovery mode; earlier immutable obligations survive that block and later classification.

- AC-007: After completed promotion and cleanup, every required repair gate
  uses the same strictly verified promoted commit. Preserve the full inherited
  gate order, immutable history, current fingerprints and fresh gate-specific
  evidence. Active execution keeps its existing integration target. Missing or
  changed promotion, incomplete cleanup and stale evidence remain denied; do
  not recreate a retired checkout or reuse earlier successful gate receipts.

- AC-008: After a successful repair and before the first revalidation gate,
  admit existing frozen remaining tasks through a classifier-owned prerequisite
  continuation when they must establish the final integration commit. Bind the
  complete task closure, dependencies, claims, predecessor admissions, locked
  plan and sidecars, current settled basis and epoch, repair authority and initial
  integration HEAD. Preserve the untouched cursor, all required gates, histories
  and lifetime budgets. An admission is neither repair dispatch nor gate credit.
- AC-009: One canonical continuation predicate constrains phase routing, Stop,
  dispatch observation, allocation, arming and first claim. Require fresh steering
  after admission and immutable assignment permits. Retain ordinary native,
  resource, conflict, acceptance, integration and full-wave checks. Stale or
  partial bindings and unrelated tasks fail closed; a new failure invalidates
  further admissions without preventing normal result intake or safe teardown.
- AC-010: Complete prerequisite work only from ordinary admitted task results,
  native termination, integration, combined validation, completed waves and
  quiescence. Then replay every original gate against the stable final HEAD.
  Reject gate recording, sealing and promotion while the continuation is active;
  exact crash replay cannot duplicate work, grant gate credit or reactivate an
  invalidated receipt under a later repair.

- AC-011: A proven allocation prohibition for an exact same-run running wave
  whose allocation completed without workers must not block an independent
  eligible wave. Authenticate its locked plan, task definitions, current base,
  complete physical reservation and classifier prohibition under project-before-
  capacity locking. Require no worker, assignment, attempt, runtime lease,
  launch, recovery, partial allocation, worker checkout, Git registration or
  branch ref. Preserve the physical charge, reservation receipt, original queue
  position and all history. Missing, stale, corrupt, partial or unsupported proof
  grants no exclusion; active work and other-run waiters retain existing fairness.
  Exclusion changes only worker fairness, never allocation authority, physical
  release, wave completion, deferral, acceptance or repair budgets.

#### Negative Criteria

- NC-001: No second worker engine, manual cursor restoration, discarded failure evidence, automatic checker retry, compatibility path or live-trial migration.
- NC-002: No expansion of unchanged-commit environment recovery when unrelated invalidations remain, and no acceptance claim from synthetic tests alone.

#### Validation Method

Review classifier, Stop guard and gate consumers against immutable provenance and the canonical pair; apply scoped alignment and installation parity checks.

#### Test Method

Reproduce the independent checker failure before repair, then verify ordered cumulative gates, exact replay, archived progress, failed repairs, tampered provenance and final-dispatch continuation with existing current-commit and fingerprint controls.

#### Evaluation Method

Run full installed preflight and a new native three-tier trial after cleanup. Preserve failed reports and distinguish runtime implementation evidence from canonical browser acceptance and UAT.

<!-- /REQUIREMENT: REQ-064 -->

<!-- REQUIREMENT: REQ-065 status=active priority=P1 type=feature -->
### REQ-065: Report dated Jira involvement through connected MCP tools

#### User Story

A user needs a concise report of Jira tickets they were involved in, reusable
across organizations and compatible connected Jira deployments.

#### Acceptance Criteria

- AC-001: Provide jira-report with optional --user EMAIL_OR_ID, --date
  YYYY-MM-DD and --title TEXT, plus side-effect-free -h/--help. Default to the
  authenticated user and the preceding 90 times 24 hours; explicit dates start
  at local midnight and end at collection start. Title matching is a literal,
  case-insensitive substring combined with identity and interval selection.
- AC-002: Include dated creation, reporter, assignment-to-user, Participants
  additions, authored changes, any authored comments, and explicit contribution
  or resolution credit in others' comments. Old relationships without qualifying
  interval evidence do not count.
  Resolve unique identities and distinguish comment creation from verified edits.
- AC-003: Emit one row per ticket with Ticket #, Title, Date and Status. Link
  ticket numbers, use latest qualifying recorded involvement, preserve current
  status verbatim, and sort newest involvement first then ticket key.
- AC-004: Discover existing MCP capabilities and paginate candidate issues and
  required comments/history. Standalone searches cover third-party credit and
  apply exact event times locally. Report inaccessible, truncated or unavailable
  evidence without claiming exhaustive absence or company-global visibility.
- AC-005: Keep source and fixtures company-neutral, read-only, self-contained and
  portable; integrate catalog, metadata, plugin lists and focused evaluations.
- AC-006: Resolve the applicable Participants field and selected account through
  verified connector metadata and stable identities. A dated addition by any
  actor or independently proven initial membership qualifies; unchanged current
  membership and another actor's removal do not. Later removal preserves prior
  qualifying additions. Confirmed field absence is non-applicability; ambiguous
  or unavailable field/history evidence remains a stated coverage limitation.

- AC-007: For create-document performance reports, limit discovery to the
  verified subject's activity and recorded roles with the caller's date
  bounds. Apply the same dated evidence rules within that scope and return
  private evidence and coverage. Preserve broad standalone discovery.

#### Negative Criteria

- NC-001: Do not infer involvement from mere mentions, stale assignments, another
  user's edit timestamp or current role fields lacking dated evidence. Do not
  infer participation dates from current or calculated Participants membership,
  issue.updated, display-name similarity or an unrelated member's addition.
- NC-002: Do not infer Done from comment prose, silently truncate results, install
  or repair connectors/authentication, write Jira, or save reports automatically.
- NC-003: Do not embed real accounts, ticket data, private URLs or credentials in
  public skill sources, tests or documentation.

#### Validation Method

Validate the portable/Codex/Claude skill profiles, catalog wiring, generic
sources and npx copied payloads; apply scoped code/security and alignment review.

#### Test Method

Use synthetic trigger and output cases for attribution, dates, identity,
substring selection, deduplication, hostile content and partial evidence.

#### Evaluation Method

Separate static, distribution, fresh native triggering, comparative output and
live MCP evidence. Missing higher-tier evidence remains explicit.

<!-- /REQUIREMENT: REQ-065 -->

<!-- REQUIREMENT: REQ-066 status=active priority=P0 type=feature -->
### REQ-066: Retain verifier-owned runtime inventory diagnostics

#### User Story

Workflow maintainers need failed runtime registration to preserve decisive safe
observations through automatic cleanup and to keep development evidence separate
from clean application acceptance.

#### Acceptance Criteria

- AC-001: The private record-runtime operation discovers exactly one owned web
  and db service and derives the current image, sole shared network and named
  database volume from inspected relationships. Historical owned images remain
  cleanup targets. Ambiguity, unexpected mounts/networks, public or missing web
  bindings and published database ports fail closed.
- AC-002: Inputs are required web and health route paths and optional paired
  worker-task/assignment-digest selectors. Derive the origin from the actual
  loopback publication and preserve /api/v1/tasks. Reject complete URLs,
  alternate origins, double slashes, queries, fragments and control characters.
- AC-003: Persist immutable observations before teardown, with target identity,
  named predicates, bounded sanitized expected/observed values, time, operation
  and digest. Distinguish product predicate failures, inspection failures and
  unexpected observer exceptions without retaining raw inspection or tracebacks.
- AC-004: Worker observations consume the exact active assignment lease and
  remain development-only. Acceptance requires the clean selected revision and
  matching build. Failed observations cannot update canonical runtime inventory.
- AC-005: Preserve earlier failures; development recovery references existing
  classifier and successful recovery evidence. Unknown causes remain
  blocked_missing_evidence, and later PASS cannot silently resolve a failure.
- AC-006: Retain sanitized diagnostics in lifecycle state and reports through
  successful or interrupted cleanup. Recommend inventory, environment or browser
  investigation according to observed evidence. Version changed private contracts
  and reject incompatible active state without migrating historical reports.
- AC-007: Shared Git and native-hook consumers admit retained lifecycle state
  through its existing 1 MiB bound while keeping profile/configuration files
  bounded at 64 KiB. Reject oversized, unsafe, stale or malformed state with
  the relevant diagnostic; never discard observations to fit a consumer.
- AC-008: Read-only classifier and TDD phase observations may inspect expected
  unsealed files only on the exact registered integration checkout while the
  bound native coordinator is running the matching phase. TDD observation also
  admits its documented tests_red and tests_ready output checkpoints before the
  owned seal. Preserve objective, basis, branch, HEAD, ownership and ancestry.
  These observation purposes never admit runtime mutations, canonical inventory,
  build certification or application acceptance; explicit clean requests prevail.
- AC-009: Final historical validation retains the original admitted TDD receipt
  across owner-admitted appended corrective waves only when immutable plan bytes,
  preserved completed task definitions, original TDD seal, replan succession and
  unchanged execution identity prove that lineage. A pre-seal observation must
  bind the seal through the owner intent and its exact direct-parent commit
  relationship; the original first-wave base must match that seal. Arbitrary
  ancestors, stale acceptance and replaced or altered receipts remain rejected.

#### Negative Criteria

- NC-001: No caller-supplied resource IDs or complete URLs, compatibility aliases,
  newest-resource selection, manual application implementation by the outer
  operator, credential disclosure or weakened canonical acceptance gates.
- NC-002: No acceptance retry that erases a failure, fixture reset between UAT
  stages, or aggregate live qualification inferred from a three-tier result.

#### Validation Method

Run focused regressions, affected lifecycle/target/report suites, deterministic
preflight, source alignment, installation parity and installed checks.

#### Test Method

Cover ownership and relationship failures, stale generation and assignment,
missing lease, dirty target/build mismatch, malformed inspection, daemon failure,
observer exceptions, sensitive and oversized diagnostics, tampered receipts,
immutable failures and diagnostic survival through cleanup interruption.

#### Evaluation Method

After quiescence and installation, use a fresh frozen native three-tier trial
through normal SDLC, independent application evaluation, clean promotion, five
owned Django test classes and restart-persistence UAT. Retain failure evidence
and verify exact cleanup; report each unavailable proof boundary separately.

<!-- /REQUIREMENT: REQ-066 -->

<!-- REQUIREMENT: REQ-067 status=active priority=P0 type=feature -->
### REQ-067: Resume prepared execution after an admitted design correction

#### User Story

A native coordinator must be able to correct a proven design defect discovered
by an unmerged worker without bypassing Git ownership, losing failed work, or
reusing an assignment that belongs to the earlier contract.

#### Acceptance Criteria

- AC-001: A coordinator-only Worktree transition consumes the current proven
  DESIGN_DEFECT classification and its existing counted design dispatch. It
  revalidates design admission and any required approval without changing limits.
- AC-002: Before publication, reconcile every allocated writer from exact native
  termination or admitted-result evidence, require released runtime leases, and
  retain immutable assignment, failure, branch and worktree evidence. Retire only
  unmerged affected waves; reject partial integration and foreign or live writers.
- AC-003: The existing paired spec owner remains the sole semantic publisher.
  After publication, a Worktree-owned seal admits only the exact validated
  canonical snapshot in the registered integration checkout, stages from the
  repository root after a narrow path guard, commits it, and advances its tip.
- AC-004: Preserve the original TDD and worker lineage. Replan with fresh task,
  assignment and execution-basis identities; reject old assignments and do not
  manufacture steering, reopen TDD, admit blocked results, or weaken clean-tree
  dispatch and final-promotion gates.
- AC-005: Journal the revision before mutation and retain immutable receipts.
  Exact retries recover a commit completed before state persistence without a
  second commit, retirement, dispatch or budget charge. Changed authority,
  snapshots, parameters, unrelated dirt and unjournaled HEAD drift fail closed.

#### Negative Criteria

- NC-001: No raw Git/state workaround, compatibility alias, semantic publication
  by the execution owner, speculative repair, expanded approval authority, or
  replacement of earlier failure evidence with a later PASS.
- NC-002: This repair does not authorize integrated-wave correction, steering,
  cancellation, arbitrary contract changes, or external publication.

#### Validation Method

Use regression-first real-Git workflow fixtures, exact authority and quiescence
checks, focused owner suites, deterministic preflight and installed parity.

#### Test Method

Cover valid revision and fresh dispatch; wrong or missing classification,
unknown diagnosis, stale basis/HEAD, live writers/leases, partial integration,
unrelated files, retained evidence tampering, interrupted sealing and replay.

#### Evaluation Method

After old writers stop and exact cleanup completes, align and install the source
repair, then run a fresh native three-tier trial. Keep source checks, actual
recovery execution, application acceptance and restart UAT as separate claims.

<!-- /REQUIREMENT: REQ-067 -->
<!-- REQUIREMENT: REQ-068 status=active priority=P1 type=feature -->
### REQ-068: Carry verified issue resolutions into native merge closure

#### User Story

Maintainers can implement a saved issue batch plan and request closure after
merge, retaining individual acceptance evidence across local delivery and PR
publication without turning issue review into a delivery coordinator.

#### Acceptance Criteria

- AC-001: Plans identify accepted issue identities and individual acceptance
  criteria separately from related nonmembers. Triage comments remain concise,
  evidence-based and idempotent; accepted work remains open.
- AC-002: Implement may normalize a referenced plan once as objective input,
  freezing its digest, members, criteria and closure authority from direct user intent or an admitted full lifecycle.
  Uncommitted product/spec inputs remain prohibited. A plan cannot grant remote
  authority, and local completion remains distinct from PR creation and merge.
- AC-003: A coordinator-owned private resolution receipt binds the objective,
  plan and delivered commit to complete per-issue criterion results. Only fully
  resolved accepted members with verified lifecycle closure authority are eligible.
- AC-004: Authorized PR work refreshes live issue and exact-head evidence, posts
  concise verified implementation/validation comments and emits fully qualified
  closing references only for eligible issues. Related or partial issues stay
  open; stale, missing or conflicting evidence cannot grant closure.
- AC-005: GitHub owns automatic closure on default-branch merge. Report disabled
  or unknown capability accurately without changing settings. Merge verification
  reads actual issue states independently of exact-result CI; fresh independently
  justified closure may finish an open issue under lifecycle authority, without
  automatic reopening or overriding later human reopening.
- AC-006: Resumption preserves private provenance and verified comment receipts;
  reconcile ambiguous writes before retry, preserve human PR content and comments,
  and require explicit identification when a private handoff is unavailable.

#### Negative Criteria

- NC-001: No issue closure from mentions, worker claims alone, copied plan
  authority, same-number matches in another repo, or partial acceptance.
- NC-002: No nested implementation from triage, implicit publication/merge,
  new background service, expanded broker permissions, or public private evidence.

#### Validation Method

Run focused objective/receipt/publication regressions, affected workflow suites,
canonical validation, skill structure and changed-surface alignment.

#### Test Method

Cover mixed results, full identities, drift, absent intent, unsafe state,
retry/readback, default/nondefault targets, manual merges and disabled closure.

#### Evaluation Method

Use deterministic private-state and mocked GitHub fixtures. Report separately
source proof, installed distribution and native/live GitHub execution.

<!-- /REQUIREMENT: REQ-068 -->
<!-- REQUIREMENT: REQ-069 status=active priority=P0 type=feature -->
### REQ-069: Permit unused LFS configuration and safely retire historical Git tasks

#### User Story

Users need private reviews of ordinary repositories to work with unused global
LFS configuration, and historical task records to be reconciled without losing
history or reviving old authority.

#### Acceptance Criteria

- AC-001: Private Git commands neutralize LFS executables without modifying
  caller configuration. Actual LFS-managed paths fail explicitly before repair
  or publication; no LFS content is downloaded, uploaded or silently skipped.
- AC-002: Exact trees, effective working/index attributes and resumed execution
  are checked. Release consumers obtain clean checkout and ancestry proof from
  the same guarded canonical owner.
- AC-003: Historical audit distinguishes settled, unknown and pending effects.
  Retirement requires exact evidence, owner relinquishment or proven termination,
  and settled effects; age alone is insufficient. Uncertain records are retained.
- AC-004: Under the repository lock, archive exact record evidence durably before
  atomically replacing its grant with a non-executable tombstone. Preserve shared
  receipts and claims, replay interruptions, and never recreate old authority.

#### Negative Criteria

- NC-001: No full LFS support, global Git edits, arbitrary hook/filter execution,
  historical execution compatibility, or fabricated successful closure.
- NC-002: Audit results alone never establish owner inactivity or remote outcome.

#### Validation Method

Inspect all private Git callers, canonical lifecycle boundaries and historical
record families; keep source, installed and operational evidence separate.

#### Test Method

Use disposable Git repositories and private homes for unused and active LFS,
conditional attributes/configuration, release consumers, historical schemas,
retirement replay, changed evidence, owner activity and unknown effects.

#### Evaluation Method

Audit real historical records read-only and report each disposition. Keep native
model evaluations and real remote publication separate from local fixture evidence.

<!-- /REQUIREMENT: REQ-069 -->

<!-- REQUIREMENT: REQ-070 status=active priority=P1 type=feature -->
### REQ-070: Preserve host CPU and memory headroom during agent work

#### User Story

Codex and Claude users need durable host memory policy and reusable workload
monitoring so agent-started work protects operating-system and interactive-agent
headroom without interfering with unrelated applications.

#### Acceptance Criteria

- AC-001: Global native instructions define a 4 GiB warning threshold
  and a 2 GiB hard operational stop floor, using binary GiB. Check the execution
  host before expensive work and monitor throughout owned workload lifetimes.
- AC-002: At or below 4 GiB but above 2 GiB, show a warning and continue the
  task, including otherwise authorized workload launches. At or below 2 GiB,
  stop owned heavy work safely, report that host memory is running out, preserve evidence
  and permit only lightweight diagnosis, communication and safe cleanup.
- AC-003: Measure available/reclaimable memory using explicit platform semantics,
  not process RSS or raw free memory alone. Unsupported or hidden host visibility
  fails closed for new heavy work. Report estimates and sampling limitations;
  do not claim physical reservation or control over unrelated allocations.
- AC-004: A shared foreground supervisor checks admission, samples while running,
  and stops only its owned process group. Bounded read-only watching supports
  workflows with external resource owners. Docker/browser/remote services retain
  their exact ownership cleanup boundaries; no broad process-name termination.
- AC-005: config-codex and config-claude carry the same compact policy in their
  native templates and focused validation. Selected memory-only setup patches
  instructions with changed-file backups and preserves unrelated settings,
  hooks, roles, integrations and existing instruction text. An aligned repeat
  makes no writes or new backups.

- AC-006: Global-context-management owns CPU measurement and admission alongside
  memory. New heavy work requires fresh physical-host measurements with at least
  20 percent measured idle CPU capacity. A reading above 80 percent utilization
  defers the launch while observing for at most 60 seconds from the first high
  reading. Two consecutive complete readings at or below 80 percent permit
  recovery within that fixed deadline; transient dips never extend it. Timeout
  blocks the launch. Unknown, stale, invalid or overridden measurements fail
  closed; memory is refreshed while waiting and its independent 2 GiB stop floor
  remains immediate. Healthy running work may finish; CPU admission never kills
  jobs. Workflow owners consume the shared policy without duplicating it. This
  sampled headroom target is not reserved CPU, an OS requirement or a guarantee
  against sudden unrelated load. Repeated calls cannot grant launch permission
  during high CPU, and no daemon or shared history ledger is introduced.

- AC-007: Classify the complete proposed workload using comparable observed
  scope, startup/build work and concurrency. A measured small constituent does
  not establish that a new combined batch is lightweight. Without comparable
  evidence, require the existing fresh CPU admission before launch; preserve
  legitimate measured lightweight work and independent memory supervision.

#### Negative Criteria

- NC-001: No OS tuning, memory-pressure stress, privileged daemon, automatic
  restart, unrelated process/container termination, hook bypass or new Stop owner.
- NC-002: Policy and sampled supervision are not an absolute host reservation;
  swap capacity is not additional physical headroom and unknown is not healthy.
- NC-003: Memory interruption never becomes product PASS, resets repair budgets,
  or silently changes a frozen live trial or its retained failure evidence.

#### Validation Method

Verify native discovery against official docs, shared threshold and platform
semantics, exact source/installed parity and scoped local instruction convergence.

#### Test Method

Use synthetic threshold/pressure/unknown readings and tiny disposable subprocesses
for admission, warning, stop, interruption, descendant cleanup, normal exit and
unrelated-process preservation. Cover malformed native output, policy drift,
symlinks, no-op convergence and both host setup contracts without memory stress.

#### Evaluation Method

Separate deterministic source and installed checks, real host sampling, native
instruction discovery and sustained agent compliance. Never infer unobserved
cross-platform or future model behavior from template parity.

<!-- /REQUIREMENT: REQ-070 -->

<!-- REQUIREMENT: REQ-071 status=satisfied priority=P1 type=constraint -->
### REQ-071: Recover selector-format denials without redundant auth discovery

#### User Story

Agents need actionable auth-hook feedback that preserves a known task project
and separates local preparation from selected cloud commands.

#### Acceptance Criteria

- AC-001: Selector-format denials explain the single leading selector contract,
  splitting mixed payloads into separate calls, and one corrected retry.
- AC-002: Feedback directs reuse of an authoritative selected project without
  rediscovery or verification; absent or conflicting project evidence routes
  to read-only diagnosis before retry.
- AC-003: Local preparation stays unprefixed; a separately selected command
  receives only its selected project's renewable auth context.

#### Negative Criteria

- NC-001: Recovery must not relax selector parsing, rewrite a denied payload,
  invoke setup, modify credentials or IAM, or imply auth is broken.

#### Validation Method

Compare hook feedback, diagnosis instructions, process cases and runtime tests.

#### Test Method

Use isolated fixtures for local preparation followed by a selected script,
separate-call controls and discovery guards; make no live cloud requests.

#### Evaluation Method

Verify installed parity separately from fresh-session loading and model behavior.

<!-- /REQUIREMENT: REQ-071 -->

<!-- REQUIREMENT: REQ-072 status=active priority=P0 type=feature -->
### REQ-072: Verify worker completion and recover exact worktree effects

#### User Story

Users need recoverable parallel work and independently verified integration,
including tasks already satisfied without changes.

#### Acceptance Criteria

- AC-001: Reconcile interrupted merge commits only against durable exact intent;
  validate recorded integration ancestry and identities on every success replay;
  retain ownership evidence until path, registration and local ref are absent.
- AC-002: Require authoritative worker quiescence on success, failure, timeout
  and cancellation before result admission, slot reuse, recovery or cleanup.
  Direct process exit alone does not prove descendant termination.
- AC-003: Complete waves only with immutable producer-admitted validation bound
  to wave, execution basis, exact candidate SHA/tree, task results, evaluator,
  required checks and relevant environment. Preserve final qualification gates.
- AC-004: Support verified_no_change with independent acceptance evidence,
  exact unchanged clean base, termination and released resources. Create no
  synthetic commit/merge. Dependants wait for full-wave acceptance.
- AC-005: Share contracts between Implement and SDLC. Preserve prior failures,
  source changes, normal Git hooks and exact non-force cleanup. Unsupported old
  contracts fail clearly without migration or compatibility aliases.

#### Negative Criteria

- NC-001: No success from model assertions, parent exit, empty diffs or stale
  evidence. Never reclaim foreign resources or bypass workflow ownership.

#### Validation Method

Use focused real-Git, subprocess, receipt and scheduler regressions plus alignment.

#### Test Method

Inject failures at effect/receipt boundaries; cover no-change/mixed waves,
forged evidence, surviving children, source drift and resource reconciliation.

#### Evaluation Method

Separate source, disposable installation, fresh native workers, application and
hosted-scale qualification; missing evidence remains NOT_RUN or PARTIAL.

<!-- /REQUIREMENT: REQ-072 -->

<!-- REQUIREMENT: REQ-073 status=active priority=P1 type=feature -->
### REQ-073: Align SDLC verification with current owners and complete fixture cleanup

#### User Story

Workflow maintainers need trustworthy deterministic and native qualification,
clear failure attribution and complete cleanup of exactly owned test fixtures.

#### Acceptance Criteria

- AC-001: Deterministic fixtures consume current worker-result and coordinator
  contracts without weakening production validation or inventing live evidence.
- AC-002: One suite catalog owns commands, timeouts and capability dependencies.
  Reports distinguish suite failures from dependent impacts, retain elapsed time
  and completed results on interruption, and provide bounded execution progress.
  Failed static or fixture prerequisites do not launch regression suites.
- AC-003: Standalone destroy covers validated lightweight and live fixtures,
  preserves sanitized reports and cleanup records, and returns ALREADY_DESTROYED
  only when both fixture classes are absent. Creation cleans previous owned state
  before preflight; terminal automatic cleanup covers both unless keep is selected.
- AC-004: Cleanup serializes mutations, validates ownership and writer quiescence,
  checkpoints before removing ownership material and resumes exact interrupted
  deletion. Missing profiles, foreign state or unsafe paths remain untouched.
  After both fixture classes are absent and native process absence is proven,
  archive the complete terminal registration ledger before retiring its unchanged
  active file. Fresh trials retain the per-trial registration bound; active or
  unknown processes, interrupted publication and changed files fail closed.
- AC-005: Source state-loader discovery, installed parity and actual native hook
  activation have distinct evidence. Setup precedes the frozen live trial;
  ordinary verification never silently repairs installations or trusts hooks.
- AC-006: Qualification requires passing deterministic checks, one fresh native
  Codex three-tier profile and verified absence of its owned resources. Missing
  other live lanes remain PARTIAL and historical failures remain preserved.

- AC-007: Validate existing fixture ownership before writes; source/design drift
  preserves the original context for cleanup. Restoring an already replaced
  context requires its original recorded hash, unchanged remaining scope and
  ownership, clean Git and no active native/live work, live manifest or cleanup.
  Preserve replacement evidence and support interruption replay without new
  generation adoption or passing evidence.

- AC-008: Read-only phase evidence observes completed corrective preparation and
  pending test-revision TDD through exact owner proofs without performing product
  transitions. Preparation stays clean and requires completed replan, active
  failed-wave authority and corrective-first work; pending TDD retains typed
  revision authority, test-only scope and quiescent writers. Runtime admission
  remains separate and rejects these recovery states.

- AC-009: The three-tier phase-planning campaign runs supplied and derived
  source scenarios as fresh sequential owned generations, with one active app,
  independent reports and exact cleanup. Freeze scenario inputs before startup;
  only the native coordinator may derive the unphased program. Preserve existing
  application, task-container, companion, statistics, native and browser oracles.
- AC-010: Observe startup once, revision-scoped planning and execution-scoped
  delivery phases with immutable attempt history. A later slice cannot replace
  an earlier slice's evidence. Historical receipts require their own accepted
  revision and owner-completed execution proof; current runtime targeting remains
  exact. Final PASS verifies every admitted slice, phase exit and current source
  obligation independently from final whole-application acceptance.

#### Negative Criteria

- NC-001: Do not add an SDLC orchestrator, compatibility aliases, synthetic PASS,
  ownership adoption, broad root deletion or source edits during a frozen trial.
- NC-002: Do not delete unrelated state, alter ordinary credentials or hooks,
  publish externally or infer native activation from source fixture execution.

#### Validation Method

Run focused fixture, suite-runner, lifecycle and evidence regressions, alignment,
full deterministic preflight, source-installed parity and a fresh Codex trial.

#### Test Method

Cover timeout, launch failure, interruption, dependency attribution, complete and
partial cleanup, replay, concurrency, unsafe paths, missing ownership, retained
reports and distinct startup/native proof, using disposable local resources.

#### Evaluation Method

Separate source, installed, native application and cleanup evidence. Validate
canonical live evidence before deletion; report unqualified lanes explicitly.

<!-- /REQUIREMENT: REQ-073 -->

<!-- REQUIREMENT: REQ-074 status=active priority=P1 type=feature -->
### REQ-074: Portable software testing in disposable containers

#### User Story

Engineers need a public product-neutral skill for actual installation, testing,
upgrade, patch and migration workflows in disposable containers, with reusable
verified baselines and independently inspected evidence.

#### Acceptance Criteria

- AC-001: Provide test-software-in-container with source testing in the exact current
  project as the default mode; explicit install/upgrade/patch/migration modes, and all-tests selecting applicable
  lifecycle operations plus tests of their results. Standalone test-only coverage
  in all-tests requires an explicitly declared preinstalled target.
- AC-002: Use image as the single starting-image selector, defaulting to Ubuntu
  24.04 for newly prepared bases. Installed-target testing requires an explicit image and never
  installs missing software. Source tests use declared project targets, otherwise
  the actual engine-native platform. Freeze image/platform and target identity.
- AC-003: Use artifact/profile/engine instead of candidate/matrix/runtime; retain
  platform, parallel, cache, output and upgrade-only release/path selectors.
  Default to four stable predecessors, direct paths and at most two concurrent
  cases. Reject irrelevant or conflicting explicit selectors and old aliases.
- AC-004: Select source suites from compatible project defaults or one unambiguous
  documented default; ask when unresolved. Lifecycle checks retain smoke and
  explicitly configured compatible default suites. Freeze target/operation
  applicability, assertions and justified exclusions;
  missing required inputs, checks or suites cannot produce an aggregate pass.
- AC-005: Support install without history, testing installed images, authentic
  upgrades, same-version patch deltas and standalone state migration without
  fabricated installed-product baselines. Follow product-owned entrypoints and
  independently verify installation, required startup and state invariants.
- AC-006: Preflight controller/runtime/product prerequisites before expensive
  setup. Separate complete execution-bundle identity from baseline identity;
  cache only quiescent verified predecessors and restore fresh writable state.
- AC-007: Preserve failed/intervened evidence, classify failure ownership, bound
  resources on the actual execution host, collect diagnostics before exact-owned
  cleanup and report phase timing/cache reuse without unmeasured speed claims.
- AC-008: Keep focused planning/evidence helpers offline and deterministic;
  commands remain reviewed harness metadata. Use the renamed schema namespace
  without compatibility parsers, while preserving historical evidence.
- AC-009: Distinguish plan-only inspection from bounded preflight-only execution.
  Neither may perform product installation, upgrading, patching or migration,
  test collection or suite execution.
- AC-010: Discover container-tests.json only within the selected project. Resolve
  CLI/profile filesystem paths from that project; invalid profiles fail. Static
  list-suites reports purpose, applicability, origin and defaults without imports
  or execution. Document every public flag/default and suite category in README.
- AC-011: Separate source campaigns from lifecycle campaigns; combined test and
  lifecycle requires explicit installed target. Source tests require execution,
  source-origin and selected-suite evidence, not invented installed checks.
- AC-012: Freeze independent collection inventories before execution, runner and
  selection identities, source/tests/harness/dependencies including directory
  modes and symlink targets. Account for each test and phase; failures remain
  FAIL and incomplete/skipped coverage cannot pass. Require an ordinary passing
  test per suite/case; exemptions are exact and predeclared.
- AC-013: Provide neutral receipts and an optional observational pytest reporter,
  retaining partial and terminal evidence. Unsupported retry/distributed modes
  block; no suite-count, exit-only or receipt-validity claim attests execution.

- AC-014: Explicit harness codex or claude enables declared source scenarios only.
  Run real agent CLIs, skills and managed hook fixtures inside disposable containers;
  models remain external. Profiles alone never opt into inference.
- AC-015: Accept exact model, API base URL, token environment-variable name,
  authentication mode, optional context capacity and required per-request output
  ceiling. Require protocol-compatible endpoints; no translation or model fallback.
- AC-016: Isolate upstream credentials in a fixed-upstream streaming relay with
  model/route admission, persistent request/byte budgets and bounded deadlines.
  Never expose host homes, credentials or engine sockets to agent containers.
- AC-017: Freeze scenario inputs, writable boundaries, native permissions, assertion
  IDs and independent verifier before execution. Verify post-state after quiescence
  in a separate networkless container; agent-authored verdicts cannot establish pass.
- AC-018: Preserve neutral v2 receipts and bind native configuration into execution
  identity. Distinguish connectivity, skill/hook behavior, incomplete coverage and
  independent verification. Static planning/listing never reads credential values;
  preflight may run bounded compatibility probes but not declared scenarios.

#### Negative Criteria

- NC-001: No provider lock-in, universal product runner, production mutation,
  automatic host-runtime installation, cloud provisioning or publication.
- NC-002: Container results certify only named observed assertions and suites,
  never VM boot, target kernel/hardware equivalence, production connectivity or
  release approval. No blanket privileged runtime or package-manager override.

- NC-003: No model serving, weight downloads, GPU inference, bundled protocol
  translation, automatic permission widening or agent-generated acceptance oracle.

#### Validation Method

Run focused helper tests, portable/native skill checks, disposable installation,
plugin/spec checks and changed-scope alignment. Exercise synthetic disposable
runtime fixtures when available; disclose missing runtime/quality evidence.

#### Test Method

Cover all operation selections, conflicting/irrelevant flags, absent history,
image/artifact integrity, patch and migration state, suite applicability, cache
identity drift, missing evidence, no-op/recovery assertions and bounded inputs.

#### Evaluation Method

Separate static checks, installation parity, fresh native triggering, output
quality and actual container execution. Preserve explicit incomplete outcomes.

<!-- /REQUIREMENT: REQ-074 -->

<!-- REQUIREMENT: REQ-075 status=active priority=P1 type=feature -->
### REQ-075: Provision and clean scenario-driven Nebius live tests

#### User Story

Agents need a portable implicitly discoverable skill to infer the smallest live
Nebius environment for the current project, test it and verify scoped cleanup.

#### Acceptance Criteria

- AC-001: Accept tenant, project, optional region, source/scenario, engine,
  timeout and quota policy; support plan, run, resume, cleanup and pure help.
- AC-002: Prefer supported cxcli components; research official Nebius sources
  and admit reviewed Python SDK adapters for catalog gaps. Freeze the scenario,
  source and adapter identity, resource ownership and acceptance criteria.
- AC-003: Delegate exact-project auth setup within an authorized live run;
  retain project Admin and tenant Viewer, never agent tenant Admin.
- AC-004: Request authorized quota increases through a verified human-admin
  console session using Playwright; deduplicate and verify effective allowances.
- AC-005: Persist mutation intent and immediate operation receipts, serialize
  run ownership and reconcile uncertain operations before retry or cleanup.
- AC-006: Attempt cleanup on every terminal path; verify absence independently,
  retain cleanup-pending evidence and preserve borrowed resources and reusable auth.
- AC-007: Qualify independent cxcli and SDK VM trials at four vCPUs, sixteen GiB
  RAM and forty GiB SSD, including guest workload checks and complete cleanup.

#### Negative Criteria

- NC-001: No target IDs, secrets, private endpoints or runtime logs in reusable
  artifacts; implicit invocation never expands task authority.
- NC-002: No SDK takeover of Terraform-owned resources, silent human credential
  fallback, retry of ambiguous writes, or cleanup success without absence proof.
- NC-003: No universal live qualification claim for untested service adapters.

#### Validation Method

Validate portable skill metadata, interfaces, canonical specs and owner alignment.

#### Test Method

Exercise journal recovery, scope/identity rejection, quota waiting, adapter
admission, concurrent resume/cleanup, partial creation and deletion failures.

#### Evaluation Method

Separate static, installation, native triggering, quality, cloud control-plane,
guest behavior and independent cleanup evidence. Record unavailable lanes.

<!-- /REQUIREMENT: REQ-075 -->

<!-- REQUIREMENT: REQ-076 status=active priority=P0 type=feature -->
### REQ-076: Evidence-bound SDLC task acceptance and deferred obligations

#### User Story

SDLC users need early applicable task acceptance with isolated container trials,
reusable preparation and optional integrated UAT under the REQ-081 policy.

#### Acceptance Criteria

- AC-001: Freeze an SDLC-owned policy covering every task criterion, applicability,
  executable checks, prerequisites and required resolution stage before dispatch.
- AC-002: Supervise applicable worker checks against frozen inputs, bind observed
  execution and cleanup to the assignment and resulting Git tree, and validate
  evidence before completion, admission and replay. Preserve native result shape.
- AC-003: Reuse verified immutable preparation layers; isolate writable containers,
  volumes and fixtures per independent trial with bounded concurrency and leases.
- AC-004: Record unavailable infrastructure or later dependencies as explicit
  deferred obligations. Allow independent work, block evidence-dependent consumers,
  and preserve obligations across corrections, promotion and aggregation.
- AC-005: Preserve actual failures and existing recovery budgets. Never reinterpret
  failures as deferral, absence as non-applicability, or task evidence as final UAT.
- AC-006: Require zero unresolved implementation obligations for publication.
  Classify optional UAT separately under REQ-081; unavailable UAT never blocks
  implementation or otherwise eligible publication. Preserve actual failures.
- AC-007: Extend deterministic and native SDLC verification for early acceptance,
  deferred resolution, cache reuse, isolation, final UAT and exact-owned cleanup.

- AC-008: Read complete immutable source through bounded batched Git object
  requests rather than one subprocess per file. Preserve exact object identity,
  size, bytes, path and mode checks, private-index isolation, timeout and child
  cleanup. Reject truncated, reordered or extra protocol output. Measure the
  complete snapshot and acceptance path separately from check execution.

#### Negative Criteria

- NC-001: No single shared mutable runtime across all tasks, cloud provisioning,
  generic container engine, public command changes or backward-compatibility shim.
- NC-002: No supplied PASS label, receipt hash or task test substitutes for observed
  execution, cleanup, independent final acceptance or actual installed activation.

#### Validation Method

Run focused contracts, source alignment, both-host installed parity and Codex live verification.

#### Test Method

Exercise successful and adversarial policy, evidence, lifecycle, debt, admission,
publication and recovery paths, including ordinary SDLC and Implement regressions.

#### Evaluation Method

Require observed early task tests, isolated trials, deferred resolution, final
Playwright journeys, persistence, aggregate acceptance and verified cleanup.

<!-- /REQUIREMENT: REQ-076 -->

<!-- REQUIREMENT: REQ-077 status=active priority=P0 type=feature -->
### REQ-077: Repair classified baseline defects after TDD sealing

#### User Story

Coordinators need to correct proven test fixture defects found by active workers
without rewriting immutable assignments or losing failed trials and TDD evidence.
Mechanical Python formatting defects in the admitted baseline need the same
preservation guarantees without broadening a worker claim or changing taxonomy.

#### Acceptance Criteria

- AC-001: Admit test repair in an active unmerged wave through a current counted
  localized TEST_DEFECT dispatch bound to objective, specs, plan, basis and HEAD.
- AC-002: Require exact native writer termination, quiescent validation and
  released leases; retain failed work, assignments, results and original TDD.
- AC-003: Freeze explicit existing tracked test files and review exact corrected
  bytes against unchanged criteria; seal only those files in registered integration.
- AC-004: Reject canonical specs, independent acceptance harnesses, changed
  policies, symlinks, unrelated dirt, stale authority, partial merge and unsafe replay.
- AC-005: Append corrective tasks in a new plan and basis while preserving started
  definitions; rerun invalidated gates. Test repair alone cannot prove acceptance.
- AC-006: Release exact stopped worker slots after reconciliation. Before a fresh
  wave, archive safe bounded sealed-revision candidates with recoverable Git and
  file evidence, verify exact ownership, retire their checkouts, then release
  physical capacity. For otherwise safe candidates whose content is sensitive
  or exceeds archive bounds, publish a protected in-place retention disposition
  bound to exact identity, termination and bounded streaming fingerprints. Keep
  all bytes, refs, indexes and physical capacity until a separately verified
  successor under AC-016 completes; reject drift or unsafe replay. The original
  in-place receipt alone never permits copying, removal or capacity release.
- AC-007: Publish current retained diagnostics at the integrated checkpoint before
  environment recovery and sealing. Allow replacement promotion and subsequent
  independent execution with verified protected diagnostics when capacity permits.
  Report retained cleanup and resource exhaustion truthfully; never infer absence,
  completion or release, including from a falsely empty inventory.
- AC-008: Classify failures between waves from an actual quiescent historical
  prefix and planned unallocated next wave, bound to current basis, HEAD and plan.
  Count VALIDATION_DEFECT through the existing validation route; preserve per-issue
  allowance, previous dispatches and pending repair obligations.
- AC-009: Preserve exact termination proof admitted by a sealed revision across
  coordinator renewal. Validate complete assignment/writer membership and unchanged
  native observation/reconciliation evidence. Historical replay never admits a
  fresh observation or restores the predecessor's mutation authority.

- AC-010: Admit Python formatter-only baseline corrections through exact counted
  VALIDATION_DEFECT authority for files outside every allocated active-wave
  assignment's exact or prefix write claims. Freeze tracked paths, modes, baseline
  hashes, formatter identity/version/configuration and independently reviewed output.
  Require unchanged AST, comments, pragma associations and accepted criteria;
  exclude canonical specs, instructions and frozen independent harnesses.
- AC-011: A reviewed helper-only closure for mechanical validation revision may
  be admitted from one exclusive terminated blocked assignment without launching
  another worker.
  Bind its old basis, actual blocked receipt and unchanged candidate. Preserve
  original basis/assignment identities; require that exact helper closure through
  sealing and publish a fresh basis only through ordinary corrective replanning.

- AC-012: Count a proven replacement-plan criterion-identity or resource-review
  refusal after a sealed test, design or validation revision and before a new
  wave is admitted. Typed intake binds the actual failed operation, immutable
  rejected plan and complete referenced evidence, current basis/HEAD and stopped
  retained writers. Reproduce only its canonical pure validator; never execute
  retained caller code. Keep missing-intake repair separate from the plan defect.
  Preserve the pending revision repair and all budgets. Reviewed helper drift
  grants diagnostic intake only; normal replanning alone selects a fresh basis
  and new tasks.

- AC-013: A test-only revision without helper adoption may coexist with peer
  work only when current frozen claims, registered checkout and branch identities,
  authority, evaluator ownership and runtime bindings prove isolation. Apply the
  same proof through preparation, authoring, sealing and replay; shared or
  ambiguous effects retain global quiescence. A partially reconciled target
  retains its claims until exact owner-produced retirement completes.
- AC-014: Test revision may adopt a reviewed helper closure from a mixed wave
  only after every affected global allocation is independently proven stopped.
  Bind blocked candidates to current result and termination proofs; bind admitted
  siblings to verified result, acceptance, admission and exact candidate commit.
  Freeze the complete proof and reject changed peers, active leases, missing
  membership, unstarted reservations or uncertain liveness. Exact partial replay
  may finish only the owner-produced retirement. Preserve history and budgets;
  helper adoption grants no fresh task, acceptance carry or completed repair.

- AC-015: A TEST preparation may prospectively preserve an ordinarily admitted,
  unintegrated peer's committed regular-file delta for a fresh task. The first
  version accepts only original wave assignments without prior preservation,
  diagnosis or regression-oracle bindings; authenticate typed selection before
  rejecting unsupported variants. Bind full immutable original owner proof and
  self-contained commit/tree/changed-blob evidence before supersession. Preserve
  every task field except fresh identity/position and explicit producer mapping,
  use fresh criterion IDs and retain exact executable checks. Require ordinary
  clean start, synchronous journaled materialization with unchanged HEAD/index,
  fresh acceptance and all subsequent gates. Interrupted prestart recovery needs
  exact native termination, fenced restoration of only proven writes and ordinary
  pristine requeue; preserve claims, spent identities, history and budgets.
- AC-016: The retirement owner may replace an eligible sensitive-content in-place
  disposition with an immutable, separately qualified successor in a designated
  same-run owner-private recovery store. Exclude active/current candidates,
  integrations and current-contract history. Preserve the original receipt,
  complete working contents including ignored files, modes, empty directories,
  link text, raw index and staged/resolve-undo/cache-tree object closure, and
  complete HEAD history. Bound streaming, storage and verification; reject unsafe
  ownership, drift or unsupported contents without removal. Prove recovery independently of the
  original checkout and Git database before exact removal and again afterward;
  release capacity only after verified absence and owner reconciliation. Journal
  explicit attempt identities and exact activity-lock ownership before effects.
  Preserve partial attempts, resume intact publication cuts by independent
  rederivation, and fail closed on corruption or unknown writer ownership.
  Read-only observation never publishes or repairs evidence. Sensitive contents
  remain protected, never ordinary diagnostics or public output. The successor
  grants no donor/import or acceptance authority and changes no repair budget.

#### Negative Criteria

- NC-001: No reopening TDD, editing assignments, false design classification or
  failure-history removal; no arbitrary source writes or compatibility aliases.

#### Validation Method

Run typed owner checks, alignment, canonical validation and installed parity.

#### Test Method

Use real Git fixtures for exact commits, retention, replan, interruption and
adversarial stale, live, tampered or expanded scope.

#### Evaluation Method

Separate deterministic transition proof, native recovery and final acceptance;
preserve failed reports and independently verify owned cleanup.

<!-- /REQUIREMENT: REQ-077 -->

<!-- REQUIREMENT: REQ-078 status=active priority=P0 type=feature -->
### REQ-078: Unified PR lifecycle and verified issue completion

#### User Story

Maintainers need one evidence-backed PR lifecycle across reusable skills and
hosted automation, with meaningful status and independently justified issue closure.

#### Acceptance Criteria

- AC-001: Plain review assesses, safely repairs and labels; full lifecycle effects
  require explicit user intent or enrolled policy. Labels never grant authority.
- AC-002: Use under-review, testing, being-fixed, manual-merge, blocked,
  closed and merged as primary statuses when supported.
- AC-003: Preserve early usefulness assessment and independent closure proof.
  Route live failures through causal diagnosis, owner repair and fresh trials;
  known defects, intervention and pending cleanup cannot be waived.
- AC-004: Adopt large conflicts in one replacement PR with complete contribution
  coverage, individual feature commits and inherited origin, authority and budgets.
  Preserve the original until merged-result coverage is independently verified.
- AC-005: Share the original three-hour and two-attempt request limits; accepted
  repair/adoption publications count once. Terminal work needs manual continuation.
- AC-006: Assess each linked issue independently. Prefer native closure and permit
  explicit verified closure under lifecycle authority when still open. Preserve
  later human reopening, scope changes and objections; verify every effect.
- AC-007: Reconcile terminal labels, comments and issues through narrow completion
  records without restarting implementation, admitting backlog work or remerging.

- AC-008: Optional --label and --pr-batch select one repository-wide batch,
  default five, oldest-created first. Freeze identities before effects; never
  refill or automatically continue. Preserve no-flags selected-PR behavior.
  Terminal labels audit all states without restarting repair or merge; other
  labels select open PRs including drafts. No new batch-wide deadline applies.
- AC-009: Deduplicate directly closing-linked issues across selected PRs; assess
  each independently through the read-only issue adviser. The outer owner alone
  applies authorized effects, with separate label/comment/closure verification.
  Linked issue count is independent of the PR cap; no recursive backlog triage.

- AC-010: Optional --pr requires one PR number, URL or branch and resolves
  exactly one target. It overrides syntactically valid --label and --pr-batch
  options with a concise ignored-options notice; it does not discover a batch
  or check the ignored label's existence. Reject missing/malformed values,
  repeated/unknown flags and a positional selector combined with --pr before
  discovery. Unresolved or ambiguous targets stop without fallback.
- AC-011: Explicit --pr review routes by actual state and live labels:
  terminal state/labels audit first, then being-fixed coverage assessment,
  otherwise ordinary review. Ignored options never set labels or supply lineage.
  Preserve authorized status updates, independent linked-issue assessment and
  all existing authority limits. Existing positional/no-flags selection and
  label-only batches retain their rules.

- AC-012: An explicit review-and-close request includes completion of directly
  closing-linked issues independently resolved on the current default branch,
  unless the user excludes issue changes. Selecting only one PR does not exclude
  its issues. Plain review, report-only, Plan Mode and active SDLC retain their
  existing limits; a closure request grants no merge or broader processing.
- AC-013: Before returning from authorized superseded-PR closure, assess each
  linked issue against its reported defect and accepted criteria. Verify the
  resolving merged work still covers current default, publish/read back concise
  evidence, close resolved issues as completed, and verify state/reason. Keep
  unresolved issues open with exact gaps; do not turn optional suggestions or
  unrequested live/release qualification into new acceptance gates.
- AC-014: Reconcile interrupted completion without duplicate comments or effects.
  Fresh source/scope drift, human reopening or objections invalidate dependent
  evidence. A renewed explicit closure request may finish outstanding issues
  for an already-closed PR without reopening it. Preserve per-issue outcomes,
  permissions and enrolled completion ownership; unsupported effects stay pending.

- AC-015: Establish intent from frozen PR, discussion, issue and accepted
  project evidence. Research material decisions, preserve equivalent solutions
  and review the entire diff, callers, recovery and cross-project behavior.
- AC-016: Keep required changes, material questions and external blockers
  distinct. Advice cannot block. Missing essential evidence or failed required
  validation prevents readiness. Reassess changed revisions and decisions.
- AC-017: Use one verified primary status plus applicable blocked reasons
  needs-information and needs-changes. Preserve unrelated labels and edited
  comments. Reuse one contributor summary separately from passing evidence.
  Report absent labels and partial writes without administering the catalog.
- AC-018: Share explicit native invocation, methodology and evaluation cases
  across both agents and the isolated consumer with unchanged arguments.
  Strict report-only requests must never dispatch a publishing operation.

#### Negative Criteria

- NC-001: No merges from labels, contributor prose, failed evidence or partial
  adoption; no authority or budget reset through replacement PRs.
- NC-002: No credential expansion, protection bypass, implicit fork writes,
  report-only effects, hidden uncertain writes or false live qualification.

#### Validation Method

Focused controller and skill contracts, independent review, lint, canonical
validation, changed-scope alignment and disposable installation parity.

#### Test Method

Exercise success, failed live remediation, labels, adoption coverage, origin
restrictions, deadlines, retries, issue drift and later human reopening.

#### Evaluation Method

Separate local deterministic evidence from installed and hosted qualification.

<!-- /REQUIREMENT: REQ-078 -->

<!-- REQUIREMENT: REQ-079 status=active priority=P0 type=feature -->
### REQ-079: Recover bounded SDLC input errors and enforce readiness

#### User Story

Coordinators need routine admissible input corrections to proceed automatically,
required steering to precede execution, and bounded explainable recovery without
weakening independent acceptance or serial wave barriers.

#### Acceptance Criteria

- AC-001: Owner-issued structured feedback permits two correction submissions
  within five active minutes for unpublished document formatting/structure or helper input
  rejected before effects. Bind the allowance to the same logical phase operation
  or assignment across candidate changes, worker replacement and restart.
- AC-002: Preserve rejected candidates and feedback. Exhaustion returns to the
  existing classifier. Missing acceptance content, semantic changes, executed
  checks, permission failures and uncertain effects use normal classification.
  Preserve four feature-repair dispatches and blocker ceilings.
- AC-003: Owners supply complete arguments, working directories, verified helper
  paths and result schemas. Supported read-only checks reuse canonical validators;
  result ingestion and independent acceptance remain coordinator owned.
- AC-004: Coordinator readiness binds accepted objective, specs, context,
  applicable plan and decision evidence before planning, preparation and dispatch.
  Changed relevant inputs invalidate it; timestamps, checkpoints and steering's
  own outputs do not. Missing or stale readiness returns pending owning work
  without charging a repair dispatch. Hooks guard and verifiers observe.
- AC-005: Independent diagnostic questions may use normally two, at most three
  read-only helpers, each bounded to five minutes or the remaining shared deadline.
  Reserve shared native capacity and enforce scoped passive tools, no recursive
  delegation, tests, repairs or external mutations. Otherwise diagnose serially.
  Reconcile contradictions and observed termination before one diagnosis-v3.
- AC-006: Reject negative, boolean and fractional diagnostic time values. Persist
  observation identity, charged time and exhaustion outcome atomically; replay
  never charges twice and overlapping helper time is charged as a union.
- AC-007: Preserve owner-specific worker, wave and retained-worktree defaults:
  Implement uses 4/8/16, while Agentic SDLC uses REQ-089's run-wide policy. Refill
  independent slots promptly within observed capacity and memory. Preserve claims,
  dependencies, leases and barriers. Record bounded phase timing and idle reasons;
  require completed duration and observed overlap before claiming speedup.

- AC-008: After all waves finish, the execution owner may checkpoint a reviewed
  nonmaterial canonical pair before fresh validation. Bind publication, objective,
  basis, exact bytes and Git parent/tree; reject unrelated dirt and active writers.
  Keep completed wave receipts and repair counts unchanged; checkpointing never
  seals delivery or authorizes promotion. Validate the clean candidate separately.
- AC-009: Preserve interpreter invocation paths, including virtualenv symlinks,
  while binding validation executable bytes. Browser evaluation may repeat only
  for a distinct clean candidate at the counted repair's current evaluation gate,
  before UAT. Retain every attempt; any failed browser attempt requires a new trial.

#### Negative Criteria

- NC-001: Generic SPEC_CONFLICT or nonzero exit cannot exempt a repair. No
  retrospective reclassification, renewed allowance, cross-wave implementation,
  new orchestration framework, public lifecycle flags or compatibility shims.
- NC-002: Do not confuse role names with enforced read-only capabilities or local
  checks with installed activation and live qualification. Preserve failed trials.

#### Validation Method

Focused regressions, affected shared Implement checks, deterministic preflight,
changed-scope alignment and source/installed parity precede fresh live testing.

#### Test Method

Exercise correction boundaries and exhaustion, fourth completion/fifth refusal,
readiness ordering/freshness/convergence/tampering, atomic replay, capacity races,
helper termination/contradictions/fallback and within-wave overlap/refill/barriers.

#### Evaluation Method

Freeze installed source before a fresh complete disposable delivery trial. Verify
application, API/database, browser UAT, restart persistence, promotion, aggregation
and exact cleanup. Declare intentional repair, nested recovery and budget stop
separately; retain all original qualification obligations and failed archives.

<!-- /REQUIREMENT: REQ-079 -->

<!-- REQUIREMENT: REQ-080 status=active priority=P1 type=feature -->
### REQ-080: Factual workflow statistics throughout execution

#### User Story

Users need named architecture facts before execution, auditable progress during
execution and a complete or explicitly partial final account.

#### Acceptance Criteria

- AC-001: For SDLC before the first owning phase, and for Implement after intake
  and architecture collection but before `prepare-specs`, report the accepted objective and known
  named layers/components from the accepted objective, design and existing code,
  independently
  of task decomposition. Distinguish declared/planned and observed/existing facts,
  stable component references, source digests, disagreements and unresolved gaps.
- AC-002: Group known features/tasks by primary component, recording additional
  touched components without double counting logical tasks. Show undecomposed
  slices, dependencies, planned waves and configured limits separately.
- AC-003: During execution, report current phase/wave, named task states,
  accepted/running/waiting/remaining counts, recorded elapsed intervals, separate
  launch/worker attempts, observed overlap, available capacity and idle reasons.
  Preserve revision-bound initial scope and report subsequent scope changes.
- AC-004: Final reports separate submission, acceptance and integrated delivery;
  report per-task/per-phase timing, workflow elapsed, pauses, accumulated task
  time, actual overlap, recovery overhead, promotion/cleanup outcomes and gaps.
  Blocked, interrupted and failed runs have explicitly partial reports.
- AC-005: Use compatible monotonic clock provenance with UTC presentation.
  Missing or interrupted measurements and reboot discontinuities are unavailable,
  never zero. Concurrent task durations are not workflow elapsed or CPU usage.
- AC-006: One deterministic projector serves saved Markdown/JSON and existing
  SDLC status and Implement progress reporting. Implement reports actual running workers
  separately from reserved slots through its public progress-report action.
  Coherent snapshots fail to unavailable on contention. Status is
  read-only. Deduplicated automatic summaries cover phase/plan/result/wave,
  recovery, pause and terminal changes. Preserve sanitized reports through cleanup.
- AC-007: Statistics never accept work, schedule workers, consume repair budgets,
  change steering freshness or undo completed product transitions on report failure.
  Initial reports are immutable; later snapshots bind objective/plan/task revisions.
  Failed initial capture remains an explicit gap; later reports are never backdated.
- AC-008: Implement phases derive from bootstrap, execution, validation and delivery
  records. Completeness refers to its accepted objective, with unplanned scope
  explicit before plan acceptance. Aggregation and cleanup require their own records.
- AC-009: Freshly verified execution bases may be reused only inside the same
  protected transition, without lock release, external validation or relevant
  mutation. Every later transition verifies changed plans, instructions, helper
  identities, missing files, symlinks and steering independently. Heartbeats avoid
  full reporting scans; nested observations of one transition are deduplicated
  without losing distinct launch, result, acceptance, recovery or delivery events.
- AC-010: Compare frozen baseline, reporting-enabled and optimized implementations
  with identical repeated unprofiled fixtures. Record latency, verification counts,
  bytes hashed and lock duration; report added reporting cost separately from gains.
  No speedup is claimed without measurements; profiling is separate from benchmarking.

- AC-011: Implement verification binds a successful deterministic preflight and
  the installed verifier, workflow dependencies, hooks, browser assets and lockfiles
  before native execution. Recheck the exact frozen catalog before continuation,
  result admission and cleanup; code drift cannot qualify the same trial.
- AC-012: Browser UAT is lifecycle-owned Playwright execution against the exact
  owned loopback origin and promoted Git head. Require hashed assertions and trace,
  UI create/update/reload behavior, API/database correlation, restart persistence
  and proven browser cleanup. Prose stage PASS cannot substitute for evidence.
- AC-013: Attempted native failures remain FAIL when projects are aggregated;
  unavailable or incomplete observations remain PARTIAL. Preserve failed attempts.
- AC-014: Keep stable verifier-root ownership identity independent of generation
  schema. The sole root-marker version is 1 and supported active generation version
  is 2. Reject other or ambiguous markers and unsupported active generations without
  conversion, adoption, alternate roots or mutation of archived history.

#### Negative Criteria

- NC-001: No ETA, duration prediction, time-completion percentage, compatibility
  shim, dashboard service, new orchestrator or cross-wave scheduling.
- NC-002: Preserve historical failed/interrupted evidence and Implement behavior
  except the requested statistics and reserved-slot status additions. Reports are
  outside decision-evidence and plan fingerprints. Preserve limits, serial barriers,
  fallback, validation and recovery; no persistent cache or history index.

#### Validation Method

Focused source regressions, shared Implement checks, alignment, full deterministic
preflight and installed parity precede a fresh frozen native delivery trial.

#### Test Method

Cover inventory without plans, component counts, scope changes, launch retries,
recovery, deduplication, concurrent reads, subsecond time, clock changes, pauses,
restart, absent telemetry, report retention, overlap, refill and serial barriers.

#### Evaluation Method

Require before/during/after reports alongside independent application, API/database,
browser/UAT, restart, promotion, aggregation and cleanup evidence. Retain separately
declared repair, nested-recovery and budget-stop scenarios.

<!-- /REQUIREMENT: REQ-080 -->

<!-- REQUIREMENT: REQ-081 status=active priority=P0 type=feature -->
### REQ-081: Optional readiness-aware UAT without delivery deadlocks

#### User Story

Developers need Implement and Agentic SDLC to finish verified implementation and
eligible publication without requiring UAT infrastructure or early incomplete
application testing. They may request testing of a meaningful ready scope or
perform application acceptance themselves after delivery.

#### Acceptance Criteria

- AC-001: Default to no UAT; freeze explicit request, backend, scope and timing in
  the accepted objective, execution basis and assignments. Continue preserves it;
  material steering uses existing revisions and fencing.
- AC-002: Requested UAT defaults to the complete accepted objective/release scope.
  Permit an explicit coherent milestone; require implemented capabilities and
  dependencies before costly preparation, then environment/access/data/scenario
  readiness before assertions. A provisioning owner may create a missing target.
- AC-003: Existing environments use project harnesses directly. Container and
  disposable Nebius campaigns require explicit skill selection. Supplying an
  environment alone never requests UAT. Preserve explicit-only metadata.
- AC-004: Separate implementation admission from UAT states not_requested,
  pending, running, passed, failed and incomplete. Missing optional prerequisites
  do not block implementation, eligible PR/merge, phase exit or completion and
  never become fabricated PASS, N/A or runtime identity evidence.
- AC-005: Keep required development checks and genuine producer/consumer
  correctness dependencies mandatory. Preserve actual assertion failures, exact
  candidate identity, existing repair budgets and cleanup ownership. A detected
  product defect blocks affected publication until repaired; independent work
  continues. No automatic retries for missing optional infrastructure.
- AC-006: Retain candidate-bound late-testing handoffs after checkout cleanup.
  Later requested testing creates a new campaign rather than reopening a completed
  run. Changed candidates invalidate passed evidence. Issue closure still needs
  evidence for the issue's accepted criteria.
- AC-007: Cut over local/remote publication and frozen-state schemas together.
  Preserve unsupported old runs with restart guidance. Keep existing review, CI,
  branch protection, merge authority and merge-before-next-slice scheduling.

#### Negative Criteria

- NC-001: No implicit cloud provisioning/container campaigns, new public flags,
  mandatory UAT questionnaire, legacy adapters or silent old-state conversion.
- NC-002: No synthetic runtime receipts or claims of business signoff from task
  tests, delivery admission or an agent's automated UAT campaign.

#### Validation Method

Focused deterministic owner, hook, real-Git and remote contract checks; paired
spec validation and changed-scope alignment. Installation/native/live testing is
reported separately and is not requested by this implementation task.

#### Test Method

Cover defaults and steering; ready versus partial scope; missing dependencies and
backends; exact candidate evidence; deferred delivery across slices; final
aggregation admission; failed assertions and cleanup; continuation and handoff.

#### Evaluation Method

Use controlled fixtures to prove no optional runtime launch in the default flow.
Retain genuine executed-qualification adversarial cases and native verifier UAT
when that verifier is explicitly selected.

<!-- /REQUIREMENT: REQ-081 -->

<!-- REQUIREMENT: REQ-082 status=active priority=P1 type=feature -->
### REQ-082: Reduce implementation workflow overhead without behavior loss

#### User Story

Implement and SDLC users need less repeated coordinator work while retaining
supported functionality, flexibility, safety, recovery and truthful evidence.

#### Acceptance Criteria

- AC-001: Compare against frozen current working bytes, preserving unrelated work.
  Measure repeated unprofiled identical fixtures separately from profiling.
- AC-002: Remove redundant aggregation observations, report-history searches and
  repeated reads only within a protected, mutation-free operation. Preserve
  distinct lifecycle events, full history verification and all reference checks.
- AC-003: Keep authority and execution checks fresh across transitions, effects,
  lock release and external validation. Hook logging may reuse the observation
  that produced its decision; it grants no new authority.
- AC-004: Readiness enumerates without following links, bounds traversal before
  materialization to 4096 entries and accepts at most 4096 distinct input files.
  Directories do not consume the file allowance; overflow never truncates evidence.
- AC-005: Initial blocked-worker failure capture uses complete owner-observed
  fingerprints and the exact canonical result, commit and lifecycle identities.
  Stale capture is rejected before repair charging. Historical replay stays pure.
- AC-006: Load conditional skill detail only when relevant, retaining required
  core guardrails, self-contained assignments, native controls and continuation.
  Unchanged pending prerequisites do not cause redundant retry or research loops.
- AC-007: Verify affected behavior, failure/recovery and installation separately.
  A performance change requires passing regressions and reduced targeted work;
  native preservation and latency gains require their own observed evidence.

#### Negative Criteria

- NC-001: No new public workflow command, persistent cache, history truncation,
  weaker acceptance, new coordinator or compatibility shim. The versioned internal
  health-policy cutover follows REQ-060 and REQ-083; earlier measurements retain
  their original scope and cannot qualify the new contracts.
- NC-002: Preserve isolation, capacity, serial waves, termination, ownership,
  steering, repair ceilings, optional UAT, required checks and exact cleanup.
- NC-003: Do not reuse acceptance across phases or rewrite general checkpoint
  publication in this release. Do not hot-swap active frozen workflow dependencies.

#### Validation Method

Focused source tests and baseline differential reports, affected deterministic
preflights, changed-scope alignment and disposable installation checks.

#### Test Method

Cover attribution, repeated clocks, history corruption, concurrent source changes,
symlinks, file/traversal limits, partial promotion, stale failure capture and replay.

#### Evaluation Method

Seven randomized paired repetitions after an excluded warmup; compare counts and
latency. Compare material instruction behavior against the prior skill. Report
static, installed, runtime and quality evidence independently without invented PASS.

<!-- /REQUIREMENT: REQ-082 -->

<!-- REQUIREMENT: REQ-083 status=active priority=P1 type=feature -->
### REQ-083: Optimize shared workflow execution and complete verification

#### User Story

Implement and SDLC users need measured reductions in execution and verification
cost while preserving configured models, complete coverage and truthful reports.

#### Acceptance Criteria

- AC-001: Freeze current working bytes and preserve unrelated changes. Retain
  failed baselines and separate profiling from repeated unprofiled measurements.
- AC-002: One typed private Worktree dispatcher serves CLI and library callers.
  Preserve action restrictions, explicit cwd/environment, trusted catalog identity,
  lock ordering, reconciliation writes and fresh pre-effect/post-effect checks.
- AC-003: Reuse Git/spec observations only inside the same protected no-effect
  segment. Lock release, mutation, lease reconciliation or external validation
  invalidates reuse. No observation becomes a reusable authorization token.
- AC-004: Both verifiers check cheap prerequisites before expensive suites.
  Partition composite suites without losing any declared case or capability.
  Run at most two audited independent process groups; unaudited/native/browser/
  Docker/installation/shared-root work is exclusive. The parent owns reports.
- AC-005: Required failures stop new admission and cancel exact owned peer groups
  with proven cleanup. Preserve completed, interrupted and not-run coverage.
  Healthy tests use REQ-060 observation policy, not obsolete suite duration caps.
- AC-006: Existing statistics attribute preparation, preflight, launch, tools,
  coordination waits, validation, repair, integration and cleanup with clock
  provenance and unknown intervals. Overlapping totals are not elapsed time;
  reporting cannot change acceptance, scheduling or recovery authority.
- AC-007: Keep model and reasoning settings unchanged. Deterministic owners batch
  mechanical checks; agents retain implementation decisions and semantic review.
- AC-008: Require reduced targeted work and lower paired median fixture latency
  with equivalent outputs. Complete source/installation checks and one fresh
  complete native qualification for each workflow. Native speedup requires a
  completed comparable baseline; a failed baseline does not prove acceleration.

#### Negative Criteria

- NC-001: No dropped tests, persistent result cache, stale live acceptance, new
  orchestration framework, model downgrade or campaign duration stop.
- NC-002: No concurrent shared environment mutation, unsafe cleanup, schema shim
  or installation over active frozen runs. Keep prior evidence and repair limits.

#### Validation Method

Focused regressions, deterministic preflight, source/installed parity and scoped
skill/project alignment precede fresh native qualification.

#### Test Method

Exercise CLI/library equivalence, drift between observations/effects, process
stream bounds, cancellation, resource exclusion, complete case inventories,
fail-fast prerequisites, interruption and independent descendant absence.

#### Evaluation Method

Seven randomized paired short fixtures after excluded warmup compare frozen
baseline and candidate counts/latency. Measure complete preflight wall time
separately; qualify both native workflows and preserve partial evidence honestly.

<!-- /REQUIREMENT: REQ-083 -->

<!-- REQUIREMENT: REQ-084 status=active priority=P1 type=reliability -->
### REQ-084: Bounded delivery and recoverable workflow publication

#### User Story

Maintainers need shorter delivery with complete, identity-bound validation and
recoverable publication rather than repeated or unrelated work.

#### Acceptance Criteria

- AC-001: Ordinary protected merge completes after authoritative merge and containment.
  Required CI and code review remain mandatory; additional live UAT is opt-in.
  Release observation has four independent 28800-second non-sliding budgets.
  Observers use short atomic state locks and a separate exclusive effect lock.
  Release profiles bind exact result commits, required jobs, trusted producers and
  14-day artifact evidence; unrelated CI and Pages do not gate publication.
  Separate status observation, dispatched merge and targeted completion recovery.
  Keep AI effects disabled. Preserve original Helm archives and image intent before
  alias publication, with 90-day evidence and conflict-safe interrupted recovery.
- AC-002: Preserve user checkout state, original release identities and required
  protection, review, failure and cleanup gates.

#### Negative Criteria

- NC-001: Never treat missing evidence, skipped required jobs, uncertain effects,
  expired artifacts or unrelated successful runs as qualification.
- NC-002: Do not activate the disabled AI controller or overwrite published data.

#### Validation Method

Focused source regressions and workflow contract tests, followed by independent
installation and deployed workflow evidence at their respective boundaries.

#### Test Method

Cover exact identity, failure and skip rejection, stale attempts, concurrent
observation, interruption, duplicate notifications and retained evidence expiry.

#### Evaluation Method

Compare selected test inventories and repeated work; report observed timings and
separate local checks from deployed qualification without claiming unrun tests.

<!-- /REQUIREMENT: REQ-084 -->

<!-- REQUIREMENT: REQ-085 status=active priority=P1 type=feature -->
### REQ-085: Create a fresh branch from the current remote default

#### User Story

Start each independently mergeable task from the live remote default in a separate
linked checkout. Use an explicit in-place option when the current directory
should switch to the new branch.

#### Acceptance Criteria

- AC-001: Accept `--branch <name>`, `--no-worktree` and report-only help.
  Defaults create an independent task worktree under a repository-sibling
  directory. Report its absolute path, branch and frozen base.
- AC-002: Fetch the live symbolic default from origin and start the new
  branch at that exact commit without upstream tracking.
- AC-003: Preserve the invoking checkout, its staged and unstaged work, local
  default, and sibling branches. Refuse conflicting ownership, registration,
  paths or branch names. A dirty caller is valid in the default mode.
- AC-004: In-place mode requires a clean primary checkout, checks for unsafe
  index flags and linked registrations, and advances the local default only
  by fast-forward before switching. Preserve an active Implement delivery checkout.
  Create missing local default tracking
  only when its exact mapping is safe.
- AC-005: Honor explicit branch names literally. Generate names from the enclosing
  project folder when called there or in its descendants. At the repository root
  or outside a recognized project, use the origin repository name. Append eight
  random lowercase letters or digits and retry collisions at most ten times.
- AC-006: Recheck refs, registration and checkout identity around effects.
  Report the observed result of partial failures and retain recoverable work.
- AC-007: Use Git and Python's standard library for ordinary branch creation.
  Respect existing workflow ownership and keep publication with its owner.
- AC-008: From an independent task worktree, explicitly invoking
  `$worktree --delete` after its PR merges removes that checkout and its
  unchanged local branch. Preserve unknown local files, report their paths,
  and accept recognized disposable artifacts. Preserve all remote refs.
- AC-009: Report the primary checkout, its branch and the actual default-branch
  checkout when creating a task. After deletion or successful replay, return
  a copyable Codex /cd to the primary root and identify the local default
  checkout, if any. Cleanup requires no additional directory-change confirmation.

#### Negative Criteria

- NC-001: Branch creation must not commit, push, delete branches, reset,
  rebase, autostash, bypass hooks, change origins or overwrite ignored files.
- NC-002: Do not borrow publication grants, parse private owner schemas or claim
  concurrent-writer exclusion from state rechecks alone.

#### Validation Method

Strict target portable/Codex/Claude validation, plugin registration, scoped
review/security/lint and disposable installation parity.

#### Test Method

Executable local Git fixtures cover histories, names, collisions, preservation,
worktrees, network/hook failures and postconditions. An explicitly authorized
real-checkout run separately proves the requested post-merge transition.

#### Evaluation Method

Canonical trigger cases and deterministic behavior assertions. Report source,
real-checkout, installed-payload and native-discovery evidence separately.

<!-- /REQUIREMENT: REQ-085 -->

<!-- REQUIREMENT: REQ-086 status=satisfied priority=P1 type=feature -->
### REQ-086: Withdraw a selected GitHub release safely

#### User Story

Maintainers need one explicit invocation to withdraw a selected GitHub release
while retaining its notice, tag and commit, including immutable releases.

#### Acceptance Criteria

- AC-001: Require `--release` as an exact tag or unambiguously resolved project
  version; support `--repo`, `--project-dir`, public `--reason`, read-only
  `--dry-run`, and side-effect-free help. Invocation authorizes scoped effects.
- AC-002: Freeze repository/release/tag/commit and complete asset identities.
  Prefix the title WITHDRAWN, preserve notes, add a versioned warning, mark
  prerelease and exclude latest. Never infer a defect or replacement version.
- AC-003: Delete only inspected assets of mutable releases. Immutable releases
  receive metadata changes only and an explicit downloads-remain warning.
- AC-004: Resume via locked private atomic checkpoints with no stored notes or
  credentials. Reconcile uncertain effects; stop on conflicting changes.
- AC-005: Independently verify metadata, tag preservation, latest exclusion and
  asset removal or preservation; distinguish WITHDRAWN,
  WITHDRAWN_DOWNLOADS_REMAIN and incomplete outcomes.
- AC-006: Publication verifier and observer reject marked withdrawn releases
  regardless of remaining assets. Single-skill installation is self-contained.

#### Negative Criteria

- NC-001: Never delete releases/tags, disable immutability, modify registries,
  restore assets, recall installed copies, or perform unrelated publication.
- NC-002: Never guess monorepo prefixes, treat masked private 404 as proof,
  duplicate notices, or claim global exclusion of independent remote writers.

#### Validation Method

Focused deterministic tests, review/security lanes, portable and host metadata
validation, disposable npx packaging and scoped Codex source/install parity.

#### Test Method

Cover mutable/immutable outcomes, identity drift, pagination, permissions,
private repositories, interrupted effects, reruns, caches and publisher refusal.

#### Evaluation Method

Canonical trigger cases and deterministic outcome assertions; help/dry-run smoke
checks. Live destructive tests require an explicitly designated disposable
release. Native discovery is separate from installed-byte evidence.

<!-- /REQUIREMENT: REQ-086 -->

<!-- REQUIREMENT: REQ-087 status=active priority=P0 type=feature -->
### REQ-087: Unattended research-backed design extraction

#### User Story

As a designer, I need a complete draft package researched, reconciled and published as
traceable implementation-ready documentation without mid-run design questions.

#### Acceptance Criteria

- AC-001: `$design --extract-once <source-folder> [--project-root <target-folder>]`
  defaults to the invocation directory, freezes one source revision, writes
  documentation only and stops after reporting.
- AC-002: Every requirement and design item receives research coverage; related items
  reuse applicable evidence. Ordinary design also requires research with depth
  proportional to the decision.
- AC-003: Resolve evidence-supported gaps autonomously; retain unresolved decisions with
  stable finding IDs, exact source locators, affected REQ/FEAT IDs and required follow-
  up. Ask no design questions during extraction.
- AC-004: Preserve supplied phases or derive dependency-based phases; cover every
  obligation and use vertical implementation slices with true prerequisites.
- AC-005: Publish the canonical pair only through maintain-project-specs; retain
  independent readiness and delivery states, stable IDs and human-owned content. Plain
  folders use a typed filesystem identity without Git initialization.
- AC-006: Progress reports stage, layer, reviewed-item counts, findings and measured
  elapsed time; the final layer summary includes total elapsed and unresolved
  decisions/evidence gaps.
- AC-007: Reruns and interrupted continuations check source/target identities, preserve
  previous reviewed work and user edits, and do not claim unresolved packages or
  research as verified delivery.

#### Negative Criteria

- NC-001: No application implementation, commits, implicit SDLC startup, fabricated
  evidence, silent source omissions, or permission bypass.

#### Validation Method

Validate canonical schemas, source and item coverage, source hashes, dependency graphs
and publication receipts.

#### Test Method

Focused real-filesystem and Git transaction, inventory, evidence, reporting and roadmap
tests plus skill quality cases.

#### Evaluation Method

Separate deterministic checks, installed parity and native extraction/research
observations; keep unobserved behavior unverified.

<!-- /REQUIREMENT: REQ-087 -->

<!-- REQUIREMENT: REQ-088 status=active priority=P0 type=feature -->
### REQ-088: Continue independent SDLC work with bounded issue repair

#### User Story

As an operator, I need long SDLC runs to repair and review feature-local failures
without requiring mid-run design decisions, while retaining truthful completion.

#### Acceptance Criteria

- AC-001: One shared SDLC and troubleshooting continuation policy owns stop disposition and permits
  ten repair attempts per distinct causal issue within a feature. Independent
  issues do not share a feature-wide dispatch ceiling. Counts survive sessions,
  repeated events, issue recurrence and end-of-run review without resetting.
- AC-002: A changed issue identity requires causal-independence evidence; changed
  phase, commit, wording or session alone cannot create another allowance.
  Slice executions retain their exact affected feature mappings in reports.
- AC-003: Routine diagnosis, internal design review and new evidence gathering
  continue automatically. Localized/design and phase counters cannot impose a
  conflicting smaller repair ceiling. Standalone troubleshooting defaults to the
  same ten-per-issue rule; nested diagnosis consumes no second repair allowance. Safety, authority, user cancellation,
  uncertain effects, ownership and physical-resource limits remain enforced.
- AC-004: Exhausted or decision-dependent feature work enters an owner-private
  unresolved-features JSON registry and Markdown report with failure identity,
  evidence, attempts, scope, retained candidate and next review action. Deferral
  requires proven writer/runtime quiescence and isolation of unfinished code.
- AC-005: Continue deterministic dependency-ready independent slices; keep true
  dependency and phase-exit barriers. Deferred work is never a passing delivery.
  After eligible implementation drains, review unresolved records and retain
  concrete reimplementation actions without silently replenishing attempts.
- AC-006: No unresolved required item may pass final completion or aggregate
  promotion. Report an incomplete outcome when only unresolved work remains.
  Durable queue facts survive context renewal and interrupted operations.
- AC-007: Explicit owner adoption of current policy preserves old repair counts,
  receipts, immutable history, failed evidence and checkpoints. Support the
  prepared, unsealed, no-worker TDD lifecycle without fabricated worker state.

- AC-008: A proven recurrence of a suspended issue may enter as a fresh child
  repair under its verified ancestor's canonical identity and lifetime allowance.
  Preserve the actual newly observed operation, all suspended contexts, pending
  attempts and invalidations. Require fresh stopped evidence, causal review and
  diagnosis. Child success resumes its immediate parent normally; no ancestor
  selection, context reordering, false completion or budget renewal is allowed.

- AC-009: Independent nested repair contexts retain immutable parents and a
  bounded sixteen-frame suspension stack with exact serialized storage limits.
  This capacity is not an issue allowance: ten remains the lifetime repair limit.
  Proven defects in worker-authored, in-claim candidate tests may use fresh
  same-assignment recovery only with exact stopped evidence and file eligibility.
  Frozen acceptance, harness, configuration, specifications and declared inputs
  remain protected; changing them uses their existing typed revision owners.
  Recheck candidate eligibility at diagnostic admission and before recovery
  authorization and claim, without rejecting subsequent authorized test edits.

- AC-013: Every distinct coordinator, wave or task issue invokes the current
  Troubleshoot skill for bounded triage and follows its existing attempt,
  evidence, stop and escalation contracts. Proven mechanical causes may return
  to the existing direct classifier route; ambiguous causes require its
  diagnostic handoff. No parallel ledger or new diagnostic attempt unit is added.
- AC-014: Report repair attempts and recorded diagnostic time as separate facts.
  Follow the skill's existing retry and missing-evidence gates; do not invent
  exhaustion, a default deadline, retrospective attempts or an operator action
  that cannot change the next decision. Preserve all existing issue history.

#### Negative Criteria

- NC-001: No hidden budget reset, permission expansion, failed-code promotion,
  fabricated completion, suppressed validation, unsafe cleanup or second writer.
- NC-002: No new model/runtime/cloud selection or change to product acceptance.

#### Validation Method

Validate deterministic policy, issue accounting, dependency selection, queue
integrity, quiescence, historical adoption and strict completion with fixtures.

#### Test Method

Exercise ten attempts and denied eleventh, independent and recurring issues,
prepared TDD routing, existing four-dispatch adoption, deferred dependencies,
crash replay, tampering, final review and safety/ownership refusal.

#### Evaluation Method

Separate source tests, installed parity and real owner continuation. No local
fixture result establishes weeks-long unattended operation or product acceptance.

<!-- /REQUIREMENT: REQ-088 -->

<!-- REQUIREMENT: REQ-089 status=active priority=P0 type=feature -->
### REQ-089: Concurrent SDLC software factory with one authoritative run owner

Current applicability: new delivery follows REQ-095 through REQ-098 and
their features. The engine/coordinator rules below describe retained prior
runs and historical evidence, without reactivating old owners. Original
acceptance and consumed budgets remain binding.

#### User Story

As an operator, I need the coordinator to implement independent sections in
parallel and combine verified results, while the user-facing agent can steer
priorities and internal refactors within the accepted objective.

#### Acceptance Criteria

- AC-001: Distinguish agents from deterministic workflow owners. The user-facing
  agent steers accepted scope through recorded revisions; one native coordinator
  schedules and owns run transitions. Fresh workers own only their assignments.
  Workers run authorized tests directly. Workflow code enforces authority,
  isolation, receipts and publication; it is not another reasoning agent.
- AC-002: Expose --max-parallel-workers with run-wide default 8 and operator
  guardrail 64, and --min-available-memory-gib with default 4. Omitted values on
  continuation preserve the selected policy. Validate positive finite values;
  reject boolean/fractional worker limits and thresholds below the 2 GiB hard floor.
  Admission is bounded by ready work, policy, actual native slots and resources.
- AC-003: Pause new heavy admission at or below the memory threshold or when host
  visibility is unknown. Existing healthy workers may finish above the 2 GiB
  emergency floor; the shared host-memory owner retains emergency stopping.
  Never count swap, CPU count or container-only memory as host capacity.
- AC-004: Admit dependency-ready independent slices into isolated candidates under
  one run-wide worker/resource ledger. Preserve true phase and dependency barriers,
  deterministic fairness, complete wave reservations and retained-resource charges.
  No per-slice multiplication of the worker ceiling or hidden global-four ceiling.
- AC-005: Key phase, checkpoints, fingerprints, repair and steering by execution.
  Keep owner identity, objective, dispatch fences and aggregate summaries run-wide.
  A sibling transition cannot replace another execution's state. Reject foreign
  execution identity rather than temporarily switching a global current slice.
- AC-006: Serialize aggregate admission on a temporary composed tree. Validate
  incoming and affected requirements at the exact candidate/head, then advance
  with compare-and-swap. Release dependencies only after delivery gates and this
  aggregate receipt. Conflicts retain both candidates; no silent rebasing or
  inherited PASS across a changed composition.
- AC-007: Freeze shared canonical inputs as a cohort epoch. Queue shared
  publication until affected writers are quiescent, classify impact and replan
  affected work before admission. Unknown impact fences the cohort. Preserve old
  inputs, failures, assignments and receipts without compatibility writer paths.
- AC-008: Revise only untouched future program rows through the canonical owner.
  Delivered, prepared and reserved rows remain exact. Preserve stable IDs,
  acceptance criteria, phase barriers and complete obligation coverage/bases.
  Never remove a dependency merely to increase concurrency.
- AC-009: Upgrade active runs only at verified quiescent checkpoints through
  append-only policy/program revisions. Historical assignments continue to bind
  their original policy and basis. Do not edit run JSON or rewrite repair budgets.
- AC-010: Dispatch through typed native adapters for start and recovery, with
  actual identity, scoped grants, capacity and termination. Routine headquarters
  message relaying is unnecessary. Missing capabilities wait or fail explicitly;
  never fabricate a worker or treat archiving as capacity release.
- AC-011: Report queue, launch, implementation, tests, lock wait, integration and
  retained-resource costs separately. Verify concurrent independent execution,
  blocked dependencies, interruption replay and exact-head integration. Compare
  matched 1/2/8-worker trials before claiming throughput or time savings.
- AC-012: Headquarters owns shared SDLC skill/helper maintenance and coordinates
  scoped installation. The run coordinator retains failure capture, classification,
  accounting, checkpoints and live transitions. Use troubleshoot for installed
  workflow failures, preserve original evidence and lifetime budgets, and verify
  the original failing operation after a source-first repair. Observe declared
  installed/native checkpoints after rollout; file parity alone is not success.
  If both roles share one session, retain the same ownership boundaries without
  requiring another agent or approval for routine authorized worker tests.

- AC-013: Scope agent communication to headquarters, the current registered
  coordinator and assigned workers or directly delegated support helpers.
  Workers report to their coordinator; unrelated sessions are not run members.
  Only HQ may coordinate a proven shared-file conflict with another session,
  limited to identified files, purpose and completion boundary. A message never
  grants execution authority. Verify native sender/recipient and current scope
  before acting; retain independent owner checks. Distinguish workflow routing
  policy from host-level delivery isolation, which must not be claimed without
  a supported and verified transport control.

- AC-014: Adopt authorized in-place skill installations at the next safe
  operation boundary without requiring a versioned runtime or restarting the
  project. Freeze and review the actual changed input identities, normally settle
  the current execution basis and rerun the affected operation and its dependent
  assessments. Preserve completed tasks and unaffected checks through explicit,
  immutable impact proofs; never rewrite their historical receipts as fresh PASS.
  A quiescent successful composition may be superseded only through a counted
  helper repair with exact reviewed helper changes and independent termination
  evidence. Preserve its original successful receipt; require a fresh basis and
  candidate/composition validation before delivery.
  Unknown impact remains conservative. Installation during an operation may
  invalidate that operation's receipt, but cannot erase its evidence or force
  unrelated implementation to restart. Repeated user approval is not required
  within the already authorized objective and installation scope.

- AC-015: The coordinator observes all current executions before waiting and
  after relevant completion, phase or capacity events, admits independently
  verified results and refills eligible slots while peers continue. A bounded
  read-only dispatch projection reports reserved, running, awaiting-intake and
  queued work, fresh native/memory limits, known blockers and unknown state.
  Include unregistered, undelivered program slices and observed prerequisite
  waits; retained deferrals require owner review. Long composition evaluation
  must not hold the project transition lock or block independent coordination.
  Suggestions grant no launch, release or acceptance authority. Busy or missing
  observations never imply free capacity. Preserve existing fairness, claims,
  dependencies and all running or uncertain reservations.
- AC-016: Maintain bounded planning lookahead when the ready queue is too small.
  Propose independently testable future tasks with explicit interfaces, claims,
  dependencies and complete acceptance mappings; never rewrite started work or
  remove genuine conflicts to fill slots. Distinguish planning starvation from
  scheduling delay. Measure refill latency and accepted throughput separately
  from configured capacity; qualify eight-slot refill without claiming live
  acceleration from source tests.

- AC-017: Separate candidate worktree admission from current task-writer claims.
  Before allocation and writer entry, compare immutable task claims against the
  conservative union of active wave membership and shared worker reservations.
  Preserve existing global singleton and runtime-owner exclusions. Explicit
  reviewed resource scopes may replace only untouched future task domains,
  with exact resource identities, unchanged acceptance and retained runtime
  ownership. Unknown or interrupted
  reservations continue to block conflicts; only ordinary admission plus resource
  release discharges a task. Keep complete candidate claims for composition and
  fresh aggregate validation. Never rewrite started plans or infer incorporation
  from writer quiescence.
- AC-018: Qualify native launch capacity with actual clean-context identities and
  overlapping bounded workers, retaining failed or uncertain handles. Report the
  qualified concurrency separately from configured policy and product throughput.

- AC-019: Permit the sole coordinator to author initial tests and fixtures in a
  separate prepared, unsealed, unallocated execution while peer workers run.
  Require exact registered checkout, current plan/basis, declared TDD write paths
  and absence of same-execution assignments or writers. Exclude production edits,
  shared canonical inputs, helper installation and runtime side effects from this
  lane. Initial tests still require their own runtime authority and evidence;
  only the normal TDD seal permits implementation-worker allocation.
- AC-020: Reconcile an undersized ready queue before waiting: distinguish missing
  TDD preparation, true dependency/resource conflicts and unknown native capacity.
  Fresh, distinct, clean-context native sessions may establish a conservative
  available admission bound without asserting the host maximum. Preserve the
  existing freshness, shared-reservation and memory checks; never infer capacity
  from the number of running tasks or configured policy alone.
- AC-021: A new scoped database domain requires a frozen isolation review, exact
  runtime resource identity and preserved path/runtime exclusions. Bind reviewed
  task definitions, predecessor plan where present, unchanged acceptance and
  validation inputs, and bounded evidence. Reject missing or changed proof before
  preparation/replanning effects. Preserve existing task serialization and global
  domain meaning; no automatic reinterpretation of started or historical work.
- AC-022: A reviewed dependency-only revision of untouched future program rows
  may proceed at global quiescence with delivery-owner-verified local completions,
  canonically verified
  deferred executions and clean prepared, unsealed, unallocated candidates.
  Bind the exact original candidate identities; preserve every registered row,
  source input, acceptance obligation, mapping and phase exit. Existing candidates
  remain fenced after the epoch advances until explicit ordinary rebinding and a
  distinct locked plan establish current readiness and basis. Deferred work stays
  deferred with its failed evidence, unresolved issues and budgets unchanged;
  this operation grants neither resumption nor acceptance authority.

- AC-023: Reconcile required evidence-only canonical prose after completed
  candidate implementation through a journaled whole-cohort transition. Require
  integrated, unfinalized, quiescent candidates with accepted original waves,
  resolved recovery and parent repairs, and no advanced revalidation cursor.
  Preserve requirements, normative design, statuses, mappings, acceptance, plans,
  historical producer evidence and budgets. Keep the paired aggregate publisher
  authoritative; bind exact commit/merge trees and append candidate epochs.
  Reject cohort drift before effects and recover only journal-authorized partial
  states. Require fresh ordinary semantic settlement, execution bases, candidate
  validation and composition/delivery gates; historical PASS is never transferred.

- AC-024: A valid bound coordinator in the original logical checkout or managed
  checkout must continue the active indexed program after a slice completes or
  blocks. Treat run-wide pause, completion, cancellation and human-input controls
  separately from one execution's status. Worker and foreign sessions do not
  acquire coordinator continuation. Before stopping or waiting, reconcile all
  executions, refill eligible tasks up to the run-wide ceiling, and advance
  independent planning when the ready queue is empty. Report why slots remain
  unused; never infer program completion from an empty active wave.
- AC-025: Apply a fresh shared host-load admission guard in addition to existing
  native-slot, memory and claim checks. On a verified physical-host observation,
  require the one-minute runnable-load average below 80 percent of logical CPU
  count before new heavy admission. Unknown, invalid, stale or overridden CPU
  observations deny new heavy launches. This conservative pressure signal is not
  CPU utilization or a physical reservation. Existing healthy work may finish;
  emergency memory cleanup remains owned by global-context-management. Preserve
  historical run policies, assignments, evidence and repair budgets.

- AC-026: Freeze task, common wave and complete final acceptance separately.
  Component waves may complete before dependent integration exists, while final
  validation, aggregate composition and delivery must execute the full declared
  source checks. Reject missing final coverage before allocation and reject a
  wave receipt used as final proof. New plans use the single current schema;
  historical plans, receipts, outcomes and budgets retain their exact original
  interpretation without silent conversion or a new-plan compatibility alias.

#### Negative Criteria

- NC-001: No competing coordinators, unbounded workers, bypassed validation,
  lost evidence, silent state conversion, legacy compatibility aliases or
  changes to product acceptance from scheduler configuration.
- NC-002: Do not add a distributed runtime, broker, new agent framework, mid-operation
  mixed-input acceptance or mid-repair coordinator transfer in this change.

#### Validation Method

Validate strict policy and identity schemas, resource reservations, execution
state isolation, canonical-input epochs and unchanged completion authority.

#### Test Method

Use deterministic and real-Git tests for independent overlap, blocked fan-in,
conflicts, cross-run ceilings, native/memory limits, quiescent upgrades, prepared
row preservation, crash replay and composed-tree validation before publication.

#### Evaluation Method

Separate source, installed and native results. Measure comparable one-, two- and
eight-worker runs with all failures, overhead and capacity limits retained.

<!-- /REQUIREMENT: REQ-089 -->

<!-- REQUIREMENT: REQ-090 status=active priority=P1 type=feature -->
### REQ-090: Create themed documents, resumes, portfolios and presentations

#### User Story

Users need one standalone create-document skill to create documents, reports, resumes, portfolios
and presentations from a brief and supplied sources, with consistent themes
and content across PDF, portable HTML, DOCX, PPTX and Markdown exports.

#### Acceptance Criteria

- AC-001: Support doc, report, presentation, resume, portfolio and
  performance-feedback-report. Except for covers and performance defaults,
  omitted preferences are unspecified. The agent chooses compatible style,
  formats and appearance from the brief, audience, sources and templates.
  Explicit choices win; contradictory explicit instructions require clarification.
  Accept multiple formats with one coherent style; reject incompatible pairs.
- AC-002: Discover visual themes from keywords, descriptions and official
  public reference sites. Brand keywords mean visual inspiration, not automatic
  logos. Explicit colors express preferences subject to readable contrast.
- AC-003: Provide automatic, emphasized and excluded modes for diagrams,
  images, tables and charts. Apply exclusions semantically, independent of
  file encoding. Never fabricate data to satisfy a chart request.
- AC-004: Expose input/output, title, audience, qualitative length, num-of-pages, language, template,
  citations, page dimensions, aspect ratio, contents and speaker-note controls.
  Help is side-effect-free and inventories every public option.
- AC-005: Keep the skill self-contained with focused references, useful assets,
  deterministic helpers and explicit per-format prerequisites. Generate editable
  Office content; do not depend on separately installed document skills.
- AC-006: Deliver one offline HTML file with embedded assets, no automatic
  network requests, relocation resilience, semantic no-JavaScript reading and
  complete printing. Preserve the ten existing portable-artifact checks.
- AC-007: Render and inspect paginated artifacts, check multi-export content,
  and report incomplete or unavailable verification without claiming a pass.
  Protect inputs, templates, unrelated outputs and confidential source material.

- AC-008: A positive integer num-of-pages requests exactly that many pages,
  including front matter, references and separately paginated notes. Omission,
  null or a bare flag means no count preference. Invalid supplied counts fail.
  Use qualitative length only; reject numeric length syntax without aliases.
  Verify rendered pagination; Markdown-only requests cannot promise pages.
  Never satisfy a count with fabricated content, filler or unreadable layouts.
- AC-009: Resume output is tailored, factual and readable, with a simple
  text-first starting layout and no universal ATS guarantee. Portfolio output
  uses selected case studies with role, process, deliverables and supported
  outcomes; separate individual contributions from team results. Both styles
  support PDF, HTML, DOCX and Markdown; PPTX remains presentation-only.

- AC-010: A performance feedback report defaults to self, three calendar months
  through collection start, Jira and Confluence plus the current GitHub repo,
  brief editable DOCX in ~/Documents with a dated title, employee and period,
  Letter portrait and linked evidence. Default contents, notes, diagrams,
  images, tables and charts off. Support --since, --user, --repo and --sources
  and equivalent prose. Explicit compatible options override these defaults.
- AC-011: Verify access, one subject across services and complete, read-only
  collection for every selected source and repository. Inspect each in-window
  merged PR, credit only authors and verified code contributors or coauthors,
  and list important changes once in descending merge time across repositories. Include every
  qualifying jira-report ticket with current status and every original Confluence
  page via authenticated Rovo CQL, one linked bullet each, newest first. Omit empty sections.
- AC-012: Hold delivery on inaccessible, ambiguous or incomplete evidence, broken
  references or missing technical, editorial or rendered layout review. If all
  sources are complete and empty, explain without creating a report. Preserve
  existing files and keep private activity out of reusable state and logs.
- AC-013: For self, discover the signed-in account from each selected service
  without asking for an account, email or confirmation. Use verified stable
  IDs even when email is hidden. Hold on missing or conflicting identity
  without guessing or collecting activity. Preserve explicit --user selection.
- AC-014: Default all six styles to --no-cover-page. Accept --cover-page or
  explicit wording for one themed unnumbered opening before contents. Count
  it in exact totals and start visible numbering at 1 after it. Preserve
  useful inline titles without a cover and use semantic Markdown equivalents.

- AC-015: Begin each nonempty performance section with Executive summary.
  Deployment work has a separate concise box per affected project, including
  distinct monorepo folders, followed by one list of important linked PRs
  with dates and repository names. Jira Tickets has one box summarizing
  problems handled. Confluence Pages has one box summarizing page topics.
  Never group tickets or pages by project or space. Support all summaries
  with verified in-period evidence and distinguish involvement from resolution.
- AC-016: Use a restrained professional theme, thin rules between sections,
  native level-one sections, level-two project and detail headings and
  regular body text. Preserve editable summary boxes without layout tables
  or images and use equivalent structure in all compatible exports.
- AC-017: Place one editable statistics box above the performance sections
  on the first content page. For each nonempty repository show the selected
  merges as author and as contributor. Include distinct qualifying Jira
  tickets and original Confluence pages created when present. Count only
  listed work, once per item, and omit empty sources.
- AC-018: Keep the full display name in the header and use the verified
  first name naturally in executive summaries. Do not guess a first name.
  Each PR bullet starts with local date, repository, linked number and bold
  Author or Contributor separated by middle dots. Give the action and outcome
  on the next line of the same bullet. Author takes precedence.
- AC-019: Resolve the current GitHub repository from the invocation checkout
  including subdirectories. Explicit repositories replace that default and
  source exclusions prevent discovery. Outside a supported checkout retain
  Jira and Confluence. Require a repository for explicitly selected GitHub.
- AC-020: Scope Jira discovery to the verified person's activity and recorded
  roles for the report period. Include a ticket only for verified involvement
  by that person in the inclusive window. Select the latest matching event
  before summarizing, counting and sorting. Disclose the discovery scope.

#### Negative Criteria

- NC-001: No automatic publishing, external uploads, template macro/script
  execution, invented citations, format substitution or legacy aliases.
- NC-002: Do not take over repository specification ownership, hosted websites,
  learning-course design, or unrelated PDF/Office editing operations.

#### Validation Method

Validate skill structure, option normalization, references, generated HTML
contract parity, both plugin manifests and cross-host packaging.

#### Test Method

Exercise options, safe output paths, dependency errors, HTML and Office export,
artifact inspection, semantic visual exclusions and multi-format consistency.
Check date boundaries, verified attribution, source completeness, ordered
linked bullets, omission of empty categories and held delivery with fixtures.
Exercise self lookup without email, mismatched viewers, explicit targets and
missing evidence connecting different providers. Check cross-project PRs,
global chronology, distinct summary rules, native styles and rendered boxes.
Reconcile counts to role labels and linked items across exports. Review
first-name use, ambiguous names, cover placement and empty sources.

#### Evaluation Method

Use realistic trigger and quality cases. Report static, fresh-runtime and
comparative output evidence separately; absence of renderers remains explicit.

<!-- /REQUIREMENT: REQ-090 -->

<!-- REQUIREMENT: REQ-091 status=active priority=P1 type=feature -->
### REQ-091: Concise evidence-bound SDLC milestone diagrams

#### User Story

Users following a long implementation need concise transition updates showing
recorded delivery progress and the actual coordinator, slices, waves, tasks and
worker claims, so they can understand dependencies, concurrent work and waits.

#### Acceptance Criteria

- AC-001: Existing SDLC transition notifications and read-only status include a
  concise summary, terminal ASCII tree and deterministic Mermaid diagram from one
  coherent observed snapshot. Use the text tree in terminal clients. Mermaid
  uses a qualified terminal subset with plain shapes and bounded label lines.
  Cover delivery, phase, claim, terminal, blocker and recovery changes.
- AC-002: Show HQ and coordinator responsibilities, the current execution
  frontier, actual wave/task membership and dependencies, and claimed workers.
  Add bounded purpose keywords from admitted task names. Identify slice scope as
  derived from those tasks; waves show their batch size and task scope without
  inventing an independent title. Collapse history and bound rendered nodes.
  Separate hidden history, deferred details and display-limit omissions; their
  counts describe hidden frontier records, never completed or remaining totals.
- AC-003: Count canonical recorded slice deliveries separately from task
  acceptance, integration and promotion. State the local or remote boundary and
  observation time; a reporting projection never requalifies delivery evidence.
- AC-004: Distinguish workflow claims, reservations, terminal/deferred work and
  unobserved native liveness. Planned siblings never establish current parallel
  execution. Do not infer a live worker from an idle session or retained allocation.
- AC-005: Coalesce unchanged presentation identities, including heartbeat-only
  churn. Provide an equivalent concise text fallback, explicit unavailable data
  and factual next boundaries without manufacturing scheduler eligibility.
- AC-006: Generate safe node identifiers and fixed state labels. Purpose excerpts
  use bounded public-safe words from existing task names, never arbitrary goal
  bodies, commands, URLs, paths, native identifiers, secrets or source contents.
  Unsafe or missing names produce an explicit unavailable label. Reporting
  remains advisory and cannot block or replay product work.
- AC-007: Displayed plus hidden record counts reconcile within the decomposed
  unfinished-slice frontier, including retained retired tasks. Count dependency
  links separately from work items. Recorded deliveries retain the full program
  denominator; undecomposed slices are not silently counted as tasks or waves.

#### Negative Criteria

- NC-001: No new scheduler, agent launcher, lifecycle authority, progress journal,
  remote service, telemetry upload or throughput claim is introduced.
- NC-002: Unknown observations never become zero workers or completed work;
  previous overlap remains historical and cannot establish current activity.

#### Validation Method

Validate paired specs, renderer syntax, source packaging, cross-host resources,
coherent record projection and existing statistics notification integration.

#### Test Method

Exercise real owner transitions and pure graph cases for zero/one/multiple
claims, serial dependencies, deferred/terminal history, corrupt delivery records,
missing data, output bounds, injection, deduplication and read-only status.

#### Evaluation Method

Inspect rendered current and parallel fixture diagrams, then independently
observe the installed reporter at a normal coordinator checkpoint. Keep source,
installation, current workflow observations and native liveness evidence separate.

<!-- /REQUIREMENT: REQ-091 -->

<!-- REQUIREMENT: REQ-092 status=active priority=P1 type=feature -->
### REQ-092: Evidence-bound recovery of deferred unresolved work

#### User Story

A coordinator can investigate and repair retained unresolved work without losing
its original failure evidence, independent deliveries or lifetime issue budget.

#### Acceptance Criteria

- AC-001: Explicit coordinator admission reopens bounded diagnosis of an exact
  deferred candidate. Diagnosis alone cannot launch workers or acceptance.
- AC-002: Causal recovery requires a supported diagnosis and a counted repair.
  An explicit root decision may instead authorize current-contract revalidation
  through a fresh immutable execution generation and adjacent corrective plan.
  Charge the same issue ledger before effects, preserve its lifetime allowance
  and diagnostic time, and retain historical cause as unknown when unproven.
  Every retry still needs new evidence and a falsifiable hypothesis.
- AC-003: Append immutable recovery and renewed-deferral episodes. Preserve old
  issues, controls, candidates, results, reviews, suspended repairs and gates.
  One canonical projection distinguishes historical deferral from current state.
- AC-004: Validate current ownership, released resources, candidate identity,
  helper revisions and capacity before effects. Support stopped blocked workers
  and integrated waves with failed combined validation as distinct shapes.
  Qualify their preserved workers for ordinary delivery through immutable
  generation history and fresh protected fingerprints. Keep physical resources
  charged and failed outcomes unchanged; qualification grants no deletion or PASS.
- AC-005: Causal resolution requires causal evidence, owner-correct repair and
  original verification. Explicit current-contract revalidation may resolve
  the execution blocker only after fresh original criteria and all normal gates
  pass; its receipt must distinguish verified current behavior from historical
  causality. Historical acceptance or a diagnostic pass cannot substitute.
  Dependency release still requires ordinary slice delivery.
- AC-006: Secret screening emits bounded rule/location/revision metadata without
  matched values or commands. Checkpoints contain typed status and protected
  evidence references, not unrestricted logs. Screening decisions stay strict.
- AC-007: Diagnostic test reports retain safe failing-stage and exception/source
  metadata while excluding raw locals, credentials and uncontrolled output.
  Diagnostic instrumentation is not acceptance evidence.
- AC-008: Fresh generations retain the same slice and issue identities, original
  criteria, immutable plans, failed receipts, candidate snapshots and suspended
  parents. Verify current objective, epoch, source applicability, dependency
  delivery, reviewed helper closure and exact original oracle coverage before
  new execution. Ordinary unknown-diagnosis admission remains denied.

#### Negative Criteria

- NC-001: No force-resume flag, deleted history, reset allowance, fabricated
  receipt, synthetic worker claim, weakened assertion or PASS-only closure.
- NC-002: Missing or stale evidence remains unknown. Interrupted operations and
  changed replays cannot widen authority or duplicate capacity or repair charges.

#### Validation Method

Validate paired specs, source and installed closure, scoped owner guards and
native transition evidence independently.

#### Test Method

Exercise real-Git stopped and integrated fixtures, diagnosis restrictions,
causal admission, original verification, re-deferral, capacity, crash/replay,
security canaries, history preservation and complete parent restoration.

#### Evaluation Method

Recover retained issues through the ordinary coordinator using changed-evidence
hypotheses; report fixed, unresolved and unverified boundaries separately.

<!-- /REQUIREMENT: REQ-092 -->

<!-- REQUIREMENT: REQ-093 status=active priority=P0 type=feature -->
### REQ-093: Isolate all workflow authorship and reconcile current delivery

Current applicability: new delivery follows REQ-095 through REQ-098 and
their features. The engine/coordinator rules below describe retained prior
runs and historical evidence, without reactivating old owners. Original
acceptance and consumed budgets remain binding.

#### User Story

Developers continue normal Git work while Implement and Agentic SDLC author
all code, specifications, tests, documentation, repairs and generated files in
registered owned checkouts from committed inputs.

#### Acceptance Criteria

- AC-001: Allocate the execution checkout before repository writes on default,
  feature and supported linked-checkout starts; never import human dirt.
  Retain immutable input provenance independently of the original branch.
- AC-002: Route writes, subprocess working directories, caches and outputs to
  owned checkouts or private runtime storage, including specification publication.
- AC-003: Repair skills in registered owner checkouts with explicit claims;
  authenticate repository, scope, reviewed revision and installer destination.
  Pin immutable helper, instruction and hook bundles per run. Adoption requires
  quiescence, tests and compatibility evidence; preserve other runs and history.
- AC-004: At delivery choose the human checkout's current non-default branch.
  On default create a separate delivery branch/worktree from the fresh remote
  default. Detached or uncertain targets remain pending with an exact next action.
- AC-005: Reconcile the original input/workflow delta with current destination in
  an isolated candidate. Preserve destination intent across squash-equivalent
  history, renames, deletions, binaries and specifications. Contradictory
  requirements need a specific decision; ordinary conflicts use the workflow owner.
- AC-006: Validate exact candidate commit/tree, destination generation and runtime
  version. Reobserve before a brief locked fast-forward with checkout/index update.
  Movement invalidates prior acceptance; dirty human work is never committed or
  discarded. No run-long source reservation blocks ordinary human Git operations.
- AC-007: Journal promotion and recover uncertain effects before retry. Preserve
  failures and repair budgets across destination rebuilds. Distinguish pending,
  reconciliation-required, uncertain and delivered-with-cleanup-pending states.
- AC-008: Explicit quiescent retained-run adoption preserves pause, locked plans,
  evidence and budgets. Stable authority/input waits avoid identical retries while
  independent work continues. Adoption never resumes a paused run.

#### Negative Criteria

- NC-001: No silent old-state conversion, compatibility fallback, arbitrary
  worktree installation, global helper replacement by run repairs or human freeze.
- NC-002: Worktrees share Git refs/objects; file/index separation is not a sandbox
  against arbitrary commands, editor writes or racing uncoordinated Git actions.
- NC-003: Preserve existing public usage, phase ownership, optional UAT policy,
  bootstrap installation and native hook reload/trust ownership.

#### Validation Method

Bind checks and review to the combined result and exact runtime; inspect
specification consistency and independently verify delivery and cleanup.

#### Test Method

Use deterministic and real disposable Git cases for both workflow owners,
branch changes/deletion, concurrent delivery, conflicts, stale/forged receipts,
crashes, isolated repair bundles and paused retained-run adoption.

#### Evaluation Method

Report source tests, disposable installation parity, native activation and
observed end-to-end Implement/SDLC delivery separately. Never resume a retained
application run merely to qualify workflow changes.

<!-- /REQUIREMENT: REQ-093 -->

<!-- REQUIREMENT: REQ-094 status=superseded priority=P0 type=feature -->
### REQ-094: Continue SDLC from a new laptop session without session identifiers

#### User Story

A user can run `$sdlc-start continue [project-folder]` from any new session to
recover and continue the selected project. The optional folder defaults to the
current project. The workflow remains local skills and files, without a service.

#### Acceptance Criteria

- AC-001: Public start and continue bind the user session as HQ. A separate native
  coordinator owns execution. Discover the existing run from logical project
  identity; no session identifier or previous conversation is required from users.
- AC-002: HQ and coordinator have independent generations. Replacing HQ preserves
  a healthy coordinator and its workers. Replace a coordinator only after an
  observed ended, crashed or incapable state; idle or missing heartbeat is not
  termination. Plan Mode is incapacity, not termination or permission to bypass it.
- AC-003: Journal one launch reservation, observed native handle and successor
  claim. Reconcile uncertain launch results before another launch. An observed
  failed bound child may be retired only before any claim journal, preserving
  coordinator ownership and worker grants. Stale HQ and coordinator effects fail
  at their owners; existing workers drain safely.
- AC-004: One continuation index references authoritative checkpoint, steering,
  repair, worker, author, evaluator, runtime, resource and delivery records.
  Recovery starts with narrow authority; normal execution waits for owner checks.
- AC-005: Preserve completed bodies, original producer identity and helper hashes,
  candidates, native terminal chains, failed receipts and lifetime allowances.
  A qualified recovery verifier is distinct from the original producer. No body
  replay, synthetic identity, invented PASS or hand-edited workflow state.
- AC-006: Pending-custody recovery may use an explicitly qualified verifier before
  ordinary runtime adoption. Adopt supported retained runs through a journaled
  owner transition. Adoption preserves pause, plans, evidence and budgets.
- AC-007: Resume only after required recovery and runtime qualification. A later
  pause, cancellation or authority restriction takes precedence. HQ source repair
  and coordinator accounting remain distinct; transfer creates no new allowance.

- AC-008: A single `$sdlc-start --continue [project-folder]` request reconstructs
  delivered slices and pending phases, plans, waves, tasks and retained worktrees
  from existing owner records and Git registration. The coordinator repairs
  recoverable workflow interruptions and resumes the next unfinished task without
  requiring users to supply session IDs, branch names, paths or repair commands.
- AC-009: Historical device numbers are observations, not durable volume identity.
  Protected recovery verifies original path and inode bindings, independently held
  content proofs and current descriptor identity without rewriting old evidence.

- AC-010: Prepared initial-TDD environment recovery retries the original evidenced
  command once per charged dispatch, preserving draft content and source identity.
  Only a successful producer receipt can resolve setup; TDD qualification remains.
  Failed receipts retain their charged attempt, permit diagnosis of a different
  cause, and replay without executing the original command again.
- AC-011: Accepted material source corrections can publish at the quiescent managed
  aggregate before a new slice has an execution coordinator. Preserve source IDs,
  coverage, program and historical evidence; journal source/pair publication and
  the exact managed commit. Existing steering, epoch and replan owners admit the
  changed current basis, with fresh qualification rather than historical PASS carry.
- AC-012: Pin repair derives only clean selected driver unions. Unrelated content
  conflicts retain failed whole-merge evidence and remain obligations of ordinary
  composition. Selected-path or structural conflicts deny; prior failed projection
  journals and repair accounting remain unchanged.
- AC-013: Git content screening may recognize a Python call keyword variable
  reference only from the exact complete postimage blob and matching added-line
  coordinates. Literal credentials, bare assignments, ambiguous syntax and other
  sensitive patterns retain their existing rejection behavior.

#### Negative Criteria

- NC-001: No daemon, database, scheduler, legacy compatibility wrapper or copied
  conversation authority. Native UI ancestry does not establish workflow ownership.
- NC-002: Unknown native effects remain pending. Do not kill healthy workers,
  infer quiescence from timeouts, or silently convert unsupported retained state.

#### Validation Method

Verify role separation, owner transitions, preserved evidence and scoped authority
at actual effect boundaries. Report source, installation and native proof separately.

#### Test Method

Use real Git fixtures, fresh CLI processes, racing claims and interrupted launch,
closure, adoption and resume cases. Cover retained author success without replay,
unknown writer state, healthy coordinator reuse and unchanged Implement behavior.

#### Evaluation Method

Observe public start and continuation in disposable native sessions, then perform
separately authorized retained-project recovery. A retained application is not a
release fixture; unobserved native behavior remains unqualified.

<!-- /REQUIREMENT: REQ-094 -->

<!-- REQUIREMENT: REQ-095 status=active priority=P0 type=feature -->
### REQ-095: Deliver software with one lead and bounded increments

#### User Story

A laptop user delivers software with Codex or Claude: speed first, simple
installation and usage second, code quality third. Required correctness checks,
privacy and preservation remain mandatory.

#### Acceptance Criteria

- AC-001: Both entry skills use one active lead. Implement is independent of SDLC under REQ-099; SDLC retains its own instruction contract. New delivery requires no runner, SQLite database, daemon or cloud infrastructure.
- AC-002: The lead owns dependency order and integration. Direct implementation is the default; optional independent native workers may overlap within eight active task workers and actual host capacity.
- AC-003: Use concise private checkpoints of scope, candidates, checks, remaining work and budgets. Routine status must not recursively verify historical archives.
- AC-004: Accept scoped clean, dirty, detached, unborn or non-Git inputs without changing unrelated files or staging. Isolate conflicting concurrent writes and Git operations.
- AC-005: Integrate reviewed deltas against the actual destination and recheck concurrent changes. Preserve unrelated work and default/protected-branch safeguards. Commit and publication require their own authority.
- AC-006: Workers preserve assigned scope, original acceptance and remaining budgets. Distinguish setup, harness, product and unknown-effect failures.
- AC-007: Track actual native tasks and owned jobs; reconcile uncertain effects and prove affected writers stopped before handoff or retry. A final message alone is not cleanup proof.
- AC-008: SDLC retains lifecycle traceability; Implement uses ordinary scoped coding guidance without a mandatory change contract. Load matching engineering skills on demand without user-supplied private IDs or mandatory configuration.
- AC-009: One-off quiescent handoff preserves candidates, completed checks, failures, open obligations and remaining allowances. Old scheduler state stays paused evidence, never an automatic fallback.
- AC-010: Use scoped installation and distinguish source, installed, active and product verification. Continue actual product work after the instructions are installed.

#### Negative Criteria

- NC-001: No fleet, second scheduler, desktop popup or automatic legacy fallback.
- NC-002: Never reset budgets, weaken acceptance, overwrite unrelated work or
  claim unobserved activity.

#### Validation Method

Inspect current contracts, scoped installation and preserved evidence bindings.

#### Test Method

Use focused installer/hook tests and original bounded product checks, including
staleness, no reconnect effects and preserved failure accounting.

#### Evaluation Method

Observe resumed product work separately from source and installation checks.
Do not infer whole-project delivery or unattended execution.

<!-- /REQUIREMENT: REQ-095 -->

<!-- REQUIREMENT: REQ-096 status=active priority=P0 type=feature -->
### REQ-096: Continue active lead delivery with safe session reporting

#### User Story

A laptop user delivers software with Codex or Claude: speed first, simple
installation and usage second, code quality third. Required correctness checks,
privacy and preservation remain mandatory.

#### Acceptance Criteria

- AC-001: Entry resumes the accepted lead checkpoint without starting or reconnecting a background supervisor.
- AC-002: Assign ready independent tasks when useful; keep dependent tasks serial. Eight is a ceiling, not a required worker count.
- AC-003: Continue bounded increments during active execution, retaining blocked work while progressing independent work. Increment completion is not backlog completion.
- AC-004: One lead owns assignment and destination integration. The old scheduler cannot compete. Explicit pause/cancel takes precedence.
- AC-005: After interruption reconcile native jobs and partial effects before resuming. SessionStart is advisory and cannot restart work.
- AC-006: Report actual workers, useful progress, blockers and next action inside the active session. Process liveness is not accepted product progress.
- AC-007: Preserve delivered work and historical evidence with original limits. Do not replay completed coding or reset attempts.
- AC-008: Hooks may give bounded report-only reminders on supported events; they never plan, check products, dispatch workers or create periodic model prompts.
- AC-009: The lead derives order from accepted dependencies and nonconflicting ownership. Hooks cannot clear holds, grant scope or retry blocked work.
- AC-010: Never send desktop popups. Validate bounded reports, fixed categories/actions, per-session sixty-second deduplication and staleness. Without a hook event there is no guaranteed message or autonomous wake.
- AC-011: Sleep suspends execution. Resume from current observations without replaying missed notifications. Optional nosleep4mac remains separate and explicitly invoked.

#### Negative Criteria

- NC-001: No fleet, second scheduler, desktop popup or automatic legacy fallback.
- NC-002: Never reset budgets, weaken acceptance, overwrite unrelated work or
  claim unobserved activity.

#### Validation Method

Inspect current contracts, scoped installation and preserved evidence bindings.

#### Test Method

Use focused installer/hook tests and original bounded product checks, including
staleness, no reconnect effects and preserved failure accounting.

#### Evaluation Method

Observe resumed product work separately from source and installation checks.
Do not infer whole-project delivery or unattended execution.

<!-- /REQUIREMENT: REQ-096 -->

<!-- REQUIREMENT: REQ-097 status=active priority=P0 type=feature -->
### REQ-097: Recover retained work through a lead handoff

#### User Story

A laptop user delivers software with Codex or Claude: speed first, simple
installation and usage second, code quality third. Required correctness checks,
privacy and preservation remain mandatory.

#### Acceptance Criteria

- AC-001: The lead records task, candidate, failure, authorized correction and next stage. Workers propose gaps but cannot expand their own scope. Reuse existing authority.
- AC-002: Retain identities, failures, criteria, candidate locations and cumulative ceilings. A delivery-mode change never replenishes budgets or erases rejected proposals.
- AC-003: Reuse checks only when relevant candidate and validation inputs remain exact. Validation-only recovery skips completed coding but not invalidated or pending checks.
- AC-004: Prove affected writers quiescent and reconcile partial effects before replacing the owner. Preserve old histories without fabricated legacy admission receipts.
- AC-005: Record one-off migration inputs and hashes, completed evidence, outstanding checks, dependencies, consumed budgets and destination; preserve originals until verified integration.
- AC-006: Items blocked before a run exists may continue under the lead with their planning findings and consumed allowance retained. Real delivery in another mode is dependency evidence, not an invented old receipt.

#### Negative Criteria

- NC-001: No fleet, second scheduler, desktop popup or automatic legacy fallback.
- NC-002: Never reset budgets, weaken acceptance, overwrite unrelated work or
  claim unobserved activity.

#### Validation Method

Inspect current contracts, scoped installation and preserved evidence bindings.

#### Test Method

Use focused installer/hook tests and original bounded product checks, including
staleness, no reconnect effects and preserved failure accounting.

#### Evaluation Method

Observe resumed product work separately from source and installation checks.
Do not infer whole-project delivery or unattended execution.

<!-- /REQUIREMENT: REQ-097 -->

<!-- REQUIREMENT: REQ-098 status=active priority=P0 type=feature -->
### REQ-098: Delegate independent work without a second coordinator

#### User Story

A laptop user delivers software with Codex or Claude: speed first, simple
installation and usage second, code quality third. Required correctness checks,
privacy and preservation remain mandatory.

#### Acceptance Criteria

- AC-001: The lead evaluates accepted dependencies and conflicts across increments. No separate conversational coordinator or scheduling service is required.
- AC-002: Keep at most eight active task workers or the lower accepted/runtime/resource limit. Include other owned calls in capacity assessment; unknown jobs are not free slots.
- AC-003: Each worker receives exact ownership, bounded context, inputs, checks, remaining budget and return criteria. Use isolated candidates for conflicting operations.
- AC-004: The lead reviews deltas and serializes integration, rechecking destination preimages and relevant combined checks while preserving user edits.
- AC-005: Refill useful independent work during active execution without repeated permission or waiting for a watcher. Do not promise execution while the native session is idle or closed.
- AC-006: Distinguish assigned, running, checked, integrated and blocked work. Worker creation or a candidate alone never satisfies a delivery dependency.

#### Negative Criteria

- NC-001: No fleet, second scheduler, desktop popup or automatic legacy fallback.
- NC-002: Never reset budgets, weaken acceptance, overwrite unrelated work or
  claim unobserved activity.

#### Validation Method

Inspect current contracts, scoped installation and preserved evidence bindings.

#### Test Method

Use focused installer/hook tests and original bounded product checks, including
staleness, no reconnect effects and preserved failure accounting.

#### Evaluation Method

Observe resumed product work separately from source and installation checks.
Do not infer whole-project delivery or unattended execution.

<!-- /REQUIREMENT: REQ-098 -->

<!-- REQUIREMENT: REQ-099 status=active priority=P0 type=feature -->
### REQ-099: Implement independently of every SDLC skill

#### User Story

A laptop user can remove every SDLC skill and still use Implement for ordinary
brownfield development with its selected project isolated in Git worktrees,
while authorized changes to other projects are immediately visible in the human
checkout. Codex and Claude preserve concurrent human edits and commits.

#### Acceptance Criteria

- AC-001: Implement has no required SDLC instruction, script, hook, runtime,
  registry, database, controller, managed-worktree engine or cached-runtime
  dependency. Native Git worktrees provide isolation.
- AC-002: Existing public session actions remain explicit-only instructions;
  they require no lifecycle stages, formal increment contracts or invented
  retry budgets. Respect explicit limits and preserve real failure evidence.
- AC-003: Freeze the selected project from an explicit target folder, otherwise
  the invocation working directory, and record its canonical repository-relative
  scope and human outer checkout. Isolate writes inside that project in one clean
  owned baseline and separate candidate/worker worktrees. Authorized writes
  outside that project go directly to the corresponding paths in the current
  human checkout, including sibling projects, skills, hooks and shared files.
  A repository-root target isolates the whole repository. Changing command cwd
  or following a symlink never silently changes the selected scope. Admit at most
  four planning and sixteen implementation worker reservations. Coding, testing
  and review consume the implementation pool; planning and research consume the
  planning pool. One lead gives a managed maximum of twenty-one agents. The managed Codex
  default permits thirty spawned threads, excluding the lead; fresh activation
  and observed native capacity remain separate admission evidence.
  Count unresolved starts and obey lower observed native and host limits.

- AC-004: Installation, generic hooks, ordinary spec publication and default
  Implement verification operate with all sdlc-* source and installed folders
  absent, with no ambient or cached fallback.
- AC-005: Shared safety checks retain their behavior under neutral owners.
  Missing optional SDLC owners cannot break unrelated selected hooks.
- AC-006: Explicit migration retires proven inactive legacy publication
  authority while preserving history. Missing code never resolves active or
  uncertain ownership; ordinary subsequent work requires no historical engine.
- AC-007: Retain required engineering checks, scoped review, alignment, source
  preservation and separate publication authority. Keep legacy engine tests
  separate from the ordinary Implement verification profile.
- AC-008: Scoped installations preserve unrelated skills and hooks. Distinguish
  source checks, installation parity and actual fresh-session evidence.

- AC-009: Preserve the human branch, index and unrelated work while making
  authorized outside-project edits visible immediately. A dirty checkout does
  not require cleanup. Capture only authorized selected-project inputs coherently,
  including deletions and untracked files; later human work remains independent.
  The routing rule adds no authority for unrelated projects or other repositories.
- AC-010: Integrate each selected-project worker delta against its recorded
  input serially into the lead worktree. Give outside-project workers disjoint
  explicit ownership in the human checkout; serialize overlapping edits and
  preserve concurrent changes. Never copy an entire dirty tree over either
  destination or replay already-delivered outside-project files from a worktree.
- AC-011: Bind long selected-project checks to immutable candidate inputs.
  For outside-project changes, validate the actual human-checkout bytes and
  recheck affected preimages when applying a prepared edit. Freeze neither the
  whole human checkout nor unrelated implementation.
- AC-012: Accepted Implement authority includes selected-project local slice
  commits and exact owned-tree cleanup unless explicitly restricted. Use the
  canonical commit owner and exact selected-project scope; outside-project
  working changes are excluded from these commits and do not wait for them.
  Human source edits do not stage, commit, switch branches, push or publish.
  Existing separately authorized commit or delivery actions retain their owner.

- AC-013: Use the combined heartbeat review for periodic reports during active
  Codex Implement work: 30 minutes by default, or the explicitly selected shared
  interval. Without supported heartbeat delivery, report about every 30 minutes
  at ordinary execution opportunities. Also report at meaningful milestones,
  on request and at handoff; surface blocking help promptly. Use
  exactly eight concise fields in order. Work this interval, Done, Number of
  active workers, Current issues, Parked issues, Current Task, Next Task and
  Any help from you needed. Lead with confirmed coding starts and accepted
  coding results since the last report. Separate retries, planning and review.
  Stale or missing evidence stays unknown. Show depth only for explicit queue
  diagnostics. Task IDs carry parallel or serial labels. Done names the existing
  authorized objective's acceptance unit, its total and evidenced complete, partial,
  blocked, not-started and unassessed counts when known. Show known unfinished
  work separately from unassessed work and include the change since the last
  report. A completion percentage is available only for a current, fully assessed
  finite scope with a positive total; calculate `100 * accepted / total` to one
  decimal place and label it as units, never effort or time. Otherwise state
  percentage unavailable. Current Task names its delivery stage and next unmet
  condition. Count active implementers, including the implementing lead, and
  separately show active review/research helpers; exclude idle, queued and
  completed agents. Explain a material parallel-work dependency without changing
  dispatch capacity. Shorter host updates stay separate; do not repeat full
  reports after minor checks.
- AC-014: Reuse the existing private checkpoint and evidence. Select a stable,
  acceptance-bearing unit from the accepted plan, such as a completion check,
  deliverable or slice; do not require slices for every task. Preserve each
  unit's identity, definition and evidence basis, including candidate/profile
  where relevant. Count distinct units once across contributions and packages.
  Complete requires all applicable conditions at the declared proof boundary;
  partial evidence, commits, tests and worker reports do not establish it.
  Use mutually exclusive status counts; blocked takes precedence over partial
  when a known dependency prevents completion. Not-started requires affirmative
  evidence, while missing or stale evidence stays unassessed. Preserve the full
  scope, explain changes or reopened acceptance, and keep historical rollups and
  runtime qualification separate from current implementation progress. Reporting
  neither changes acceptance nor creates authority. A simple task need not gain
  artificial units or a denominator solely for reporting.
- AC-015: Reporting reuses the existing heartbeat and private checkpoint; it
  adds no second reporting hook, timer, service, invented percentage, ETA or
  historical audit. The same owner maintains the bounded dispatch queue required
  below; queue counts do not establish product completion. Status stays read-only
  and missing progress counts do not delay otherwise eligible work.

- AC-016: Prefix each full progress report with Report time and a fresh
  reading of the user's laptop/workstation date, local time, time zone and UTC
  offset. If that clock is unavailable, label the limitation; never substitute
  a remote execution clock or reuse an earlier report timestamp. Help remains
  tool-free after the skill loads.
- AC-017: Diagnose encountered skill, hook or helper defects through troubleshoot
  and use global-context-management's source-first repair. Route the source by
  the frozen project boundary: inside stays isolated; outside is edited directly
  in the human checkout. Align, validate and install from the reviewed source
  through the scoped installer, verify activation and resume. Preserve real
  denials, failure evidence, budgets and shared-consumer coordination.
- AC-018: Final selected-project delivery reconciles only its isolated task
  delta into the current human checkout, preserving concurrent bytes and staging.
  Reconcile already-owned outside-project worktree changes promptly into that
  checkout without waiting for selected-project completion. Resolve overlaps
  against their actual task input; preserve newer destination changes and treat
  already-present results as no-ops. Do not replay outside-project deltas later
  or silently expand an allowance to capture unrelated changes.

- AC-019: Permit independent coding preparation across accepted slices in
  isolated owned lanes when exact inputs, scope and any shared interface are
  accepted and frozen. Unfinished semantic dependencies remain blocked; isolation
  alone does not satisfy them. Serialize integration, acceptance, commit and
  baseline promotion through their existing owners. Reconcile and revalidate
  prepared results against the current accepted base before acceptance. Retire
  each accepted slice's quiescent resources without stopping unrelated isolated
  preparation. Unknown cleanup retains its evidence and resource claim; it is
  not a reason to hide unfinished work in another slice. A recorded history
  merge with a frozen manifest may require a preparatory local commit followed
  by a distinct finite repair allocation within that same logical slice.
  Preserve and prove the original unselected remainder, use normal hooks and
  owner checks for each operation, and keep the baseline unchanged. Preparatory
  history grants no product acceptance, promotion or retirement. Restore the
  exact final candidate, account for HEAD-sensitive/generated changes and
  complete all applicable checks before its final acceptance commit. A stale
  ordinary registration may instead preserve its exact original contribution
  with an ordinary-hook preparatory commit, then use a distinct finite allocation
  for history integration from the current accepted base. Keep the original
  registration immutable, preserve its entire unselected remainder and retain
  both histories. Only the fully qualified combined candidate receives product
  acceptance; unavailable ordinary hooks or owner operations remain holds.

- AC-020: Use accepted plans as execution contracts for the authorized design and maintain a bounded queue of
  its task identities and immutable input, base, scope and acceptance references
  within the existing combined hook's protected session owner. Use a lightweight
  Python standard-library module and local JSON; add no service or full-plan
  duplicate. Distinguish planned queued coding, ready coding with accepted frozen
  prerequisites and current base, and the compatible batch dispatchable now.
  Target at least ten genuinely ready coding tasks, including serial work that
  can execute one after another. Capacity and temporary resource conflicts affect
  dispatchability, not intrinsic readiness. Dependencies, explicit holds, stale
  bases and exhausted attempts prevent readiness. Exclude planning, review,
  running, reserved and proposed results from the target. Report actual counts,
  per-task execution mode and dependency/conflict reasons; unknown is not zero.
  Declare whole-pool serial execution using the reserved dispatch:serial write
  claim; derive parallel or serial status from canonical conflict declarations,
  not an independently mutable ready flag. A serial claim requires all managed
  work quiescent and excludes every concurrent managed launch. Parallel tasks
  still obey dependency, lane, resource and capacity checks. Reject malformed
  reserved scheduling claims. Preserve the stored schema and attempt history.
  At coordination points and before waiting, scan remaining accepted work beyond
  the current slice and prepare useful follow-on contracts. If fewer than ten
  can be made ready, name the concrete blocker and do or queue its planning or
  unblocking action. Never fabricate tasks, weaken dependencies or create trivial
  splits. Reject missing dependency references and cycles before publication.
  One lead owns assignments and native dispatch; queue membership grants no
  execution authority. Keep status details bounded and free of source, prompts,
  tokens and raw errors; derive counts without mutating state.

- AC-021: Cleanup requires exact registered path/ref identity, ownership,
  current consumer quiescence, delivered or explicitly superseded content and
  recoverability. Inventory staged/unstaged/untracked/ignored content and nested
  repositories. Preserve secrets only through their proper protected owner.
  Clear only exact reconciled remnants in a retiring tree, then use non-forced
  native worktree removal. Never blanket-clean/reset, follow symlinks, remove the
  parent directory or delete unrelated refs. Verify each removal independently.
- AC-022: A finite explicit recovery may consolidate existing linked worktrees
  and associated obsolete branches to the human baseline, ending with zero
  additional linked trees/related refs. Preserve unrelated local branches,
  remote refs and other-project human edits. Ordinary slice boundaries retain
  one owned baseline. Verified milestone or final delivery retires it when safe.
- AC-023: Continue resumes the existing objective and pending integration,
  promotion or cleanup, revalidating actual effects and preserving acceptance
  boundaries and cumulative failure budgets. The checkpoint retains concise
  baseline/candidate/delivery/cleanup evidence; the queue owns dispatch attempts
  without duplicating workflow authority. Preserve unresolved reservations across
  interruption and restart. A new session must not treat an empty session queue
  as proof that the same task has no prior ownership. Takeover requires validated
  carry-forward evidence and normal owner transfer; unavailable or ambiguous
  reconciliation holds new managed admission. After checkpoint invalidation,
  the same native primary may finalize an existing inactive queue through
  recovery-only reconciliation, late-handle binding, settlement and sealing.
  Require the observed stored generation, current revocation epoch and fresh
  post-boundary quiescence; never create a queue, rearm the heartbeat or admit
  new work through this path. Exact recorded-request replay may return its
  existing receipt read-only, always without dispatch permission. Status/help
  remain read-only.

- AC-024: Explicit Implement start/continue on Codex arms one combined progress,
  queue-refill and dispatch heartbeat every thirty minutes by default; an explicit
  integer interval of one through sixty minutes controls the whole review. For
  each current token the lead reviews actual tasks, prerequisites, agents, jobs
  and resources, refills eligible coding preparation toward ten, and dispatches
  useful work within the four-planning and sixteen-implementation pools and
  stricter observed limits, or explains the shortfall. Its eight-field report
  shows active and charged counts for both pools, lead one, total out of
  twenty-one and the effective native ceiling before acknowledgment. The
  ten-task target guides preparation independently of the report.
  Reuse that review; no competing reporting clock or duplicate effects for a
  consumed token. Ordinary result, steering, dependency and capacity events also
  trigger prompt refill without waiting for the heartbeat. The hook may include
  a bounded queue summary but never launches workers, calls a model, infers
  product completion or changes authority. Delivery waits for a safe boundary
  during active work; idle turns are not restarted.

- AC-025: Use one native one-shot asynchronous waiter per session, stable OS
  locks, one pending generation/token and bounded re-notification. Keep protected
  heartbeat and queue metadata beside session state without copying plan text,
  prompts, credentials or execution grants. Require native primary/session/origin
  binding and reject genuine delegated callers. Queue admission uses atomic
  revision checks, validated bounded state and a stable separate lock; lifecycle
  revocation remains independent of ordinary locks. Timer expiry, delivery,
  queue admission, actual review and native dispatch are separate evidence.

- AC-026: Pause, cancel, checkpoint and completion invalidate heartbeat state.
  Codex Interrupt, SessionEnd and startup/resume invalidate stale state
  without waiting for the timer or ordinary state lock. Compaction preserves it.
  The shared voluntary Stop decision follows AC-057.
  Stale context cannot authorize dispatch. Keep Claude heartbeat registration
  inactive until an equivalent supported interruption boundary is selected and
  observed. Install through the scoped owner and qualify at least three hours with
  six real default-interval expirations, correlated native deliveries, combined
  lead reviews/reports and exact owner cleanup. Earlier ten-minute evidence does
  not qualify the changed default.

- AC-027: Ordinary `continue` and `--continue` resume only an existing task
  owned by the current native session. Do not list, contact or search other
  sessions. If no resumable same-session task is available, direct the user to
  `$implement --continue --takeover`; do not start a new task or escalate silently.
- AC-028: Explicit `--continue --takeover` or `--deliver --takeover` discovers the current owner of an
  existing task for the exact repository and frozen project without requiring a
  session ID. Use validated task/owner identity, not titles, timestamps or stale
  checkpoint source identity. Ambiguous tasks or unproven scope require a bounded
  selection; unsupported native controls remain explicit blockers.
- AC-029: Takeover requests a cooperative source checkpoint and release bound to
  the requester, task, owner digest and checkpoint. Independently verify writer,
  worker, job and heartbeat quiescence before canonical parent-then-child transfer.
  Preserve scope, candidates, evidence, budgets and finite allowances. Neither
  inactivity nor a timeout proves release; no forced takeover or invented grant.
  Distinguish a nonmutating coordination release from source cleanup/checkpoint
  writes and receiver-owned canonical transfer. When existing durable handoff
  and sealed queue evidence remain current and all writers are quiescent, a
  source may reread and send its receiver-bound release within its actual
  communication permissions without changing files or leaving a read-only mode.
  Do not infer the receiver's mode from the source's mode. A real restriction
  on communication or still-required source mutation remains binding; never
  switch modes, forge release or bypass a control to complete takeover.
- AC-029a: The same takeover works after an in-place restart, a new native
  session and one or more forward commits on the recorded human branch. Verify
  the released branch and predecessor for each transfer. Preserve human files,
  staging and history. Reject changed branches and rewritten ancestry on ordinary handoff.
  Always reject stale owners. Reconcile overlapping changes before acceptance or delivery.

- AC-030: Reconcile uncertain transfer outcomes by exact current ownership. A
  competing owner invalidates prior release evidence; never refresh a digest and
  retry against the new owner blindly. Resume no work until the whole active
  family is reconciled. Help and status have no takeover effects; `--takeover`
  requires `--continue`. Native capabilities are checked on the executing host.

- AC-031: Before each managed spawn or reactivation, the sole lead supplies a
  complete fresh native roster covering its worker tree, reviewers, descendants
  and owned jobs. Atomic admission counts observed active workers plus pending
  or unresolved reservations, deduplicating bound native identities. Reserve
  capacity and conflicts before native dispatch; bind the returned handle to the
  attempt. Unknown outcomes, cancellation or lease expiry never free capacity
  without authoritative quiescence reconciliation. Worker completion and accepted
  task success remain separate transitions. All descendants must pass the same
  lead; workers do not delegate independently. This enforces the queue's managed
  admission limit, not global interception of native agent calls.
- AC-032: Preserve task identity, cumulative attempts, failed evidence, holds and
  budgets on retries, plan revisions, restart and takeover. Reject stale revision,
  generation, result and base identities. No silent reset, eviction or automatic
  replay of an uncertain launch is permitted. Corrupt, unavailable or exhausted
  queue storage holds new managed launches with a specific reason while ongoing
  safe work continues; do not create a fallback store or bypass native limits.

#### Negative Criteria

- NC-001: No hidden SDLC adapter fallback, copied execution engine or separate workflow scheduler.
- NC-002: No weakened security controls or fabricated product acceptance.

#### Validation Method

Inspect the full selected dependency closure and migration dispositions. Verify
queue custody, current owner binding, dependency and conflict semantics, honest
ready counts and preserved attempt history separately from native behavior.

#### Test Method

Exercise source/install/cache deletion, both host installations, generic hooks,
ordinary and retired-binding spec publication, stale registrations and retained
unrelated security controls in disposable fixtures. Exercise concurrent claims,
cap-eight admission including reviewers and uncertain starts, roster freshness,
conflicts, invalid graphs, stale generations/results/bases, interruption,
quiescence, unsafe storage and readiness shortfalls.

#### Evaluation Method

Use scoped native invocations separately from deterministic fixture tests;
report unavailable activation rather than infer it from copied files. Observe a
bounded real native reserve/dispatch/bind/reconcile cycle before claiming actual
queue-managed dispatch; do not infer throughput or global native enforcement.

- AC-033: Keep immutable task kinds as the source of pool membership. Preserve
  tasks, attempts, receipts, failures and budgets when adopting the new capacity
  policy. Require fresh complete native capacity and open-handle evidence with
  the current roster; missing or stale evidence holds admission without erasing
  intrinsic readiness. Reserve a named quiescent handle for reactivation or a new
  native slot before launch. Count idle open handles, unmatched starts and unknown
  obligations conservatively; never manufacture capacity by relabeling a task.
  Global serial exclusion covers both pools but excludes the coordinating lead.

- AC-034: Continuously plan across distinct areas of the accepted backlog with
  up to four planners, each returning one to three implementation contracts or
  specific blockers. Contracts pin acceptance, verification, owned paths,
  frozen inputs, dependencies and conflict declarations. At the next
  coordination opportunity the lead accepts, rejects or requests correction;
  accepted contracts enter the queue atomically. Worker completion never
  accepts a dependency. Dispatch useful compatible work immediately while
  replenishing toward ten; ten is not a launch prerequisite. Reserve newly
  available capacity for needed planning when the buffer is short without
  stopping healthy work or bypassing measured native/resource limits.
  A short coding buffer must use useful available planning capacity or retain
  specific evidence-backed blockers for uncovered eligible areas. One active
  planner does not explain other idle planning slots. Preserve storage and
  whole-pool serial admission; never manufacture work or treat a failed cycle
  as successful qualification.
  During active authorized work, existing tool events must also check for
  coordination debt before the periodic reporting deadline: stale observations,
  returned results awaiting settlement/acceptance, useful uncovered planning
  capacity and dispatchable work. Emit a bounded deduplicated lead instruction
  without launching agents, accepting results, blocking tools or creating a
  second timer. Process returned plans before repeating planning for that area;
  publish usable contracts and dispatch them before lengthy unrelated lead work.
  Reuse a handle only when its actual role, mode and tools permit the assignment;
  quiescence alone cannot convert a read-only planner into a coding worker.
  Planning/refill, implementation dispatch/results and periodic reporting are
  independent responsibilities of one lead and queue. Service each actionable
  responsibility in bounded turns; historical acceptance debt must not starve
  independent dispatch or useful planning. Only reporting uses the existing
  interval; event-driven coordination must not retime it or introduce competing
  dispatchers, timers or workflow state.
  Returned-work notices require a quiescent observation strictly after the
  current attempt dispatch, matching its active epoch/generation settlement floor.
  A prelaunch idle observation cannot establish later worker completion.
- AC-035: Each coordination cycle records current generation, queue revision
  boundaries, planning assignments/results/decisions, accepted contracts,
  actual native dispatch bindings, reconciliation evidence and report reference
  in the existing bounded receipt journal. Bare acknowledgments cannot conceal
  missing actions. Carry unresolved shortfalls and overdue acceptance forward
  with cause, owner, next action and revisit condition. An unexplained empty
  buffer with eligible backlog is an orchestration failure. Paused or unavailable
  observations remain unknown; task throughput is separate from stable product
  acceptance units and their deltas.
- AC-036: Preserve native event coverage and explicit event ownership. Codex
  registers one synchronous Stop arbiter for the completion decision and the
  Implement generation fence. Project-spec observation uses the canonical 2 MiB document
  limit and distinguishes oversized, unsafe, missing and undecodable files.
  Bounded literal source inspection is not helper execution; retain downstream
  write, scope, ownership, execution and Git protection.
  For Codex installation checks, distinguish a fixed current-user heartbeat
  process lookup from invoking the helper. Return only candidate process IDs.
  Keep inline interpreters, command composition and other users outside this
  exception. Preserve caller and workflow restrictions.
- AC-037: Qualify the installed loop using a frozen disposable meaningful backlog,
  actual planning, acceptance, dispatch, completion and refill for at least
  three hours and six real thirty-minute cycles. Record the two-hour/four-cycle
  milestone separately. Preserve failures, repair the causal owner and restart
  affected qualification on repaired bytes. Timer or synthetic receipts alone
  cannot pass. Leave AEP paused throughout and finish with exact owned cleanup
  and a durable handoff.

- AC-038: The active lead can terminally retire a settled coding or review
  proposal, or an obsolete queued coding/review task that has never had an
  attempt, with pinned decision evidence. Preserve its immutable specification,
  every original attempt and result, receipts, cumulative limits and historical
  failures. A never-started retirement records no output rather than inventing
  an execution. Retirement grants no acceptance, dependency satisfaction, launch
  or product-completion credit. Reject planning, queued tasks with prior attempts,
  held or accepted work, stale ownership or observations, and retry/replan of a
  retired task. Genuine base-only revalidation still uses the existing replan and
  real-attempt path; never fake a dispatch or reset a budget for disposition.
- AC-039: A short ready buffer keeps blocked planning areas and queued coding
  holds or retired prerequisites visible as bounded lead reconciliation work.
  A recorded blocker must not silently make its area disappear from subsequent
  coordination notices. Revisit notices neither declare a blocker resolved nor
  authorize planning or execution. Preserve fresh observation requirements,
  deduplication, fair action selection and the independent reporting deadline.
  Returned plans with frozen interfaces supply concrete typed coding contracts,
  including explicit dependency-waiting work; acceptance uses the existing
  atomic enqueue path. Administrative contract preparation is a lead action,
  not a reason to repeat completed planning. Distinguish prepared, planned,
  running and proposed work in diagnostics. Flag a preparation gap only if
  fresh evidence shows idle capacity waiting for eligible work to be prepared.
  Identify the limiting condition and next action.

- AC-040: Embed impact analysis and test-driven development in the ordinary
  Implement loop for both the lead and workers. Identify observable behavior,
  risks, existing tests and affected consumers before coding. Require meaningful
  feature tests and retained defect regressions. Observe the intended failure,
  passing retest and refactor checks, or explain why failing first is unsafe or
  impractical and supply independent alternative evidence. Expected test failures
  within a development cycle do not consume another worker attempt.
- AC-041: Apply comparable project gates and baseline-aware coverage. Require
  90% of changed executable code and 95% of critical changes when measurable.
  Target 80% overall, 95% in critical components and 80% branch coverage where
  supported. Protect lower existing baselines during adoption. Preserve stricter
  rules, reject missing mandatory proof and distinguish unsupported metrics
  from passing results. Require critical workflow and failure-path verification
  regardless of coverage percentages. Test mix and timing are diagnostic.
- AC-042: Scale focused checks through affected components, combined candidates
  and required qualification. Keep measurement and optional optimization out of
  routine edit cycles. Reuse only relevant current evidence. On handoff preserve
  the next unverified behavior, checks and gaps without changing ownership,
  queue formats, budgets, reporting cadence or public actions.
- AC-043: Explicit continuation releases work waiting only for the user's
  pause to end, including after verified takeover. Recheck remaining task
  holds and clear satisfied ones with evidence. Continue independent local
  work when external qualification is unavailable. Preserve task ownership,
  dependency checks, attempt history, authority limits and prior failures.

- AC-044: Explicit `--deliver` pauses backlog dispatch, finishes started work and
  consolidates all verified selected-project contributions on the recorded
  non-default human branch. Preserve independent edits and staging. Refuse
  unresolved contributions before delivery. No automatic push, PR or merge
  to the default branch. Only explicit `--deliver --takeover` may acquire
  another session's task for delivery through cooperative transfer.
- AC-045: Record and verify local delivery before retiring task-owned worktrees
  and refs. Reconcile interrupted effects without duplicate commits or forced
  cleanup. Distinguish blocked, delivered with outstanding cleanup, delivered
  and paused, and fully complete. Report residual resources and exit readiness.
- AC-046: A completed milestone permits a one-use verified continuation in the
  original session or by explicit takeover after exit. Verify delivered paths
  on the current feature branch, including after a squash. Preserve progress,
  queue history, remaining allowances and prior failures. Create fresh isolation
  only after verified acquisition. Keep ordinary checkpoint rules unchanged.
- AC-047: Suggest delivery at meaningful milestones, before major architectural
  changes or after three active development days of substantial new progress.
  Use existing reporting opportunities. Only an explicit milestone request starts early delivery.
- AC-048: Before local delivery, review each unfinished contribution against
  the candidate. Use up to four authorized read-only planners within current
  limits or lead review. Preserve each variant and its reviewed plan outside
  worktrees. Include concrete unblock steps for held work. Verify ownership,
  complete accepted work and independent restoration before branch movement
  and retirement. Recheck the bound contents at release and claim. Resume
  current plans with their original dependencies and budgets.

- AC-050: In Implement, `progress-report [project-folder]` returns the timestamped
  eight-field development report. `status [project-folder]` reports the recorded
  and observed delivery checkout, branch and commit, final-delivery authority,
  milestone or final result, blockers and PR handoff. Both are read-only.
- AC-051: Record requested final delivery to the starting feature branch once.
  After full acceptance verify scoped delivery there and report the local PR
  handoff. Preserve independent edits, worktree binding and explicit limits.
  Use `--deliver` for a requested resumable milestone.
- AC-052: After verified paused milestone delivery, the owning session may
  explicitly relocate the human checkout to a distinct registered sibling at
  the exact delivered commit. Preserve the same task, allowances, drafts,
  queue and immutable history. Require verified ownership at the new directory
  before resumption. Refuse another repository, occupied destination or stale release.
- AC-053: An explicitly authorized owner of a resumed task with a verified
  manual checkpoint may restore its recorded feature branch in the original
  checkout before milestone delivery. Require an independent, verified
  sibling copy of pending edits and staging. Preserve both refs, isolated
  work, the checkpoint and queue. Recover interruptions without overwriting
  subsequent edits or accepting a different destination.

- AC-054: The current owner can move a manually paused task's delivery checkout
  to a separate sibling on its recorded feature tip before a milestone. Keep
  open isolated slices, merge stages, reservations, queue history and budgets.
  Verify the checkpoint and both checkout images, fence the old destination
  and leave dispatch paused. Permit recovery of an interrupted handoff. The same owner can seal the relocated queue for takeover using its verified stopped generation and a fresh complete roster.

- AC-055: At implementation start and continuation, review the assigned design in
  the selected project's docs tree, including nested sources and prior slices.
  Trace accepted criteria to their normative sources. Derive missing requirements
  through the spec owner. Record changed, conflicting or inaccessible inputs and
  continue unaffected work. Reporting and help remain observations.
- AC-056: Whole-scope coverage drives planning, dispatch and voluntary exhaustion.
  Each unfinished criterion needs current work or a specific evidenced external
  prerequisite. Queue depth and a lead-declared list of eligible areas alone
  cannot demonstrate exhaustion. Keep implementation proofs separate from
  outstanding external qualification.
- AC-057: On Codex, reconcile an ordinary voluntary Stop before disarming the
  heartbeat. Continue an actionable lead turn with one concrete instruction.
  Explicit stops, native interruption, terminal decisions and exhausted limits
  retain precedence. A repeated decision without material progress reports the
  coordination fault. After reconciliation, a stale cycle requires a current
  assessment of the reviewed design, including independent eligible work and
  blocked prerequisites. A quiescent assessment awaiting outside inputs reports
  waiting with a revisit condition. Only fully verified criteria qualify as done.
  No hook may wake an idle thread or create a native Goal.
- AC-058: Account for all authorized features and their acceptance criteria,
  including missing mappings, before declaring completion. Scoped maintenance
  stays bounded. A supplied design or durable behavior uses the canonical pair.
  Preserve human decisions and derive requirements through the specification owner.
- AC-059: Final release requires current all-verified coverage bound to the
  objective and delivered candidate. Externally blocked work can pause. Reuse
  unchanged contract evidence on editorial changes and revalidate changed
  criteria and their dependents. Both hosts require independent acceptance.

#### History continuation boundary

Long-running implementation may continue through immutable historical storage
owned by the same protected queue. Preserve exact receipts, task and attempt
identities, outputs, cumulative budgets, ownership and global revision. Keep the
current working projection bounded and retain every unresolved obligation.
Unavailable history must refuse operations requiring it; it never establishes
absence, acceptance, fresh authority or permission to restart work.

<!-- /REQUIREMENT: REQ-099 -->

<!-- REQUIREMENT: REQ-100 status=active priority=P0 type=constraint -->
### REQ-100: Retire the SDLC skill catalog without removing shared support

#### User Story

Users who no longer use the SDLC workflow can remove its skills from both
agent hosts and retain their complete source in an external backup.

#### Acceptance Criteria

- AC-001: Remove every `sdlc-*` skill using the repository installer on both
  Codex and Claude. Verify installed directories and manifests are absent
  before moving the source folders outside Git to the selected backup.
- AC-002: Preserve existing edits and verify archived file bytes and modes.
  Never overwrite an existing backup or delete retained workflow evidence.
- AC-003: Remove only exclusive SDLC hooks. Preserve hooks, registrations and
  libraries used by other workflows, even when their filenames contain SDLC.
  Retained shared sources have a maintained owner outside the retired folders.
- AC-004: Remove active SDLC catalog entries, examples and missing-source CI
  commands. Record deprecation in the canonical pair and historical design.
- AC-005: Troubleshooting and ordinary Implement remain usable without any
  archived source or installed SDLC skill. Preserve historical evidence and
  distinguish installed-file checks from fresh native-session activation.
- AC-006: The shared Worktree guard must identify its own failures. Ordinary
  checkpoint text containing time estimates must not cause a home lookup.
  Keep checking actual write destinations, including protected records and
  commands following the note.
- AC-007: The shared Worktree guard recognizes exact current-branch and
  worktree-list queries among other reads. Bounded Implement source searches
  may use multiple literal patterns or files alongside documentation reads.
  Keep direct transaction ownership,
  actual Git mutations, ambiguous inline execution, dynamic write destinations,
  secrets and worker scope under their existing protections.

#### Negative Criteria

- NC-001: No workflow-state deletion, budget reset, unrelated hook removal,
  publication or automatic restoration of deprecated skills.
- NC-002: Historical records do not authorize restarting retired workflows.

#### Validation Method

Inspect both hosts, source catalogs, registrations and shared dependency owners.

#### Test Method

Use disposable installer removal and shared-hook checks, then independently
compare the real installed inventory and archived source digests.

#### Evaluation Method

Report source and installation proof separately from native runtime activation.
This retirement supersedes earlier promises to retain the SDLC installation;
older SDLC-only design and requirement records are historical. Shared contracts
continue to apply to retained skills.

<!-- /REQUIREMENT: REQ-100 -->

<!-- REQUIREMENT: REQ-101 status=active priority=P0 type=constraint -->
### REQ-101: Remaining skills and CI operate independently of archived SDLC

#### User Story

Users can install and use the entire remaining skill catalog on either host
without restoring archived SDLC skills or following unavailable SDLC routes.

#### Acceptance Criteria

- AC-001: Review every repository CI workflow and its relevant called helpers
  for archived skill paths and active SDLC execution dependencies; repair them
  at the maintained owner and retain meaningful regression coverage.
- AC-002: Review every remaining skill and its runtime/instruction dependencies.
  Current guidance does not invoke archived skills or require their sources.
  Historical records remain protected, without resuming unavailable workflows.
  Passive reporting ignores validated historical SDLC project registrations;
  current Implement reports retain freshness checks and useful warnings.
- AC-003: Install the complete remaining catalog and hooks through the canonical
  installer on Codex and Claude; verify source parity, registrations and absence
  of every `sdlc-*` skill from installed catalogs and manifests.
- AC-004: Preserve unrelated work, operator settings, shared hooks and historical
  evidence. Keep source/static, installation and native activation proof separate.

#### Negative Criteria

- NC-001: Do not restore archived skills, invent replacement SDLC coordinators,
  delete historical state or weaken retained ownership/security guards.
- NC-002: Do not infer hosted CI or fresh native activation from local checks.

#### Validation Method

Inventory all workflows and remaining skills; trace active dependency edges.

#### Test Method

Reproduce discovered failures, run focused regressions and current CI checks,
then independently compare installed source, projected hooks and manifests.

#### Evaluation Method

Report reviewed coverage, repaired findings and unobserved execution boundaries.

<!-- /REQUIREMENT: REQ-101 -->

<!-- REQUIREMENT: REQ-102 status=active priority=P1 type=feature -->
### REQ-102: Optional project-owned release version preparation

#### User Story

Maintainers need one selected release version to synchronize project-specific
metadata
without changing supported release behavior for other projects.

#### Acceptance Criteria

- AC-001: An optional project-scoped versioned contract declares command
  arguments and
  metadata files; absent configuration preserves existing project behavior and
  checkpoints.
- AC-002: Prepare/check run after existing admission checks with a bounded
  timeout,
  fixed project directory and no shell interpolation. Only preparation may
change
  declared metadata.
- AC-003: Reviewed contract identity is retained; unexpected presence, removal
  or
  modification blocks continuation. Exact merged source is checked before
tagging and
  resumed publication.
- AC-004: SCM, static and non-Python projects retain existing version and
  artifact
  checks. Enrolled repositories retain Actions version reservation and
publication
  authority.
- AC-005: The public skill flags and protected commit, PR, merge, tag and
  publication
  owners remain unchanged.

#### Negative Criteria

- NC-001: No implicit version bump, unrelated file changes or release
  publication.

#### Validation Method

Review source ownership and run focused version and release checks.

#### Test Method

Absent/static/SCM/non-Python/nested fixtures; dirty/index preservation;
failure/timeout/path escape and unexpected writes; contract drift/removal; old
checkpoints; enrollment rejection; existing release and reconciliation suites.

#### Evaluation Method

Separate source, installed runtime and live publication evidence.

<!-- /REQUIREMENT: REQ-102 -->
<!-- REQUIREMENT: REQ-103 status=active priority=P0 type=feature -->
### REQ-103: Manually invoked safe disk cleanup

#### User Story

Developers on macOS and Linux need an explicit disk cleanup skill that frees
verified disposable storage without disturbing current projects, agent sessions,
configured MCP tools or required recovery evidence.

#### Acceptance Criteria

- AC-001: Explicit invocation always reviews candidates and cleans proven safe
  classes without routine confirmation; 50 GB available is a warning, not an
  invocation or cleanup gate. Ask only when inspection cannot resolve a safety-critical
  ambiguity necessary to fulfill the explicit request; otherwise hold and report.
- AC-002: Help is tool-free and report-only performs no cleanup. Native Codex
  and Claude metadata disable implicit invocation.
- AC-003: Cleanup ranks caches, unused Docker data and finished-work artifacts
  before agent histories. Preserve task-state summaries and active or paused work.
- AC-004: Unknown safety remains protected. Verified-inactive unique history
  and unfamiliar cleanup classes require an exact disposition decision.
- AC-005: Revalidate identities, dependencies, ownership, quiescence and full
  native-operation effects; reject unsafe links, mounts and stale evidence.
- AC-006: Report observed free-space changes separately from allocation estimates.
  Install only the new skill without changing existing hooks or skills.
- AC-007: Every ranked filesystem item shows its observed folder path, allocated
  estimate and disposition. Home-relative display defines the home prefix and
  preserves the full suffix. Grouped rows list all contributing paths unless
  their measurement covers the complete shared parent. Native managed objects
  retain their names or IDs separately from host storage paths; unknown paths
  are explicit rather than inferred. Public examples use synthetic paths.

- AC-008: Distinguish immutable protected data subtrees/files from agent and state
  container roots. Protect credentials, configuration, persistent application data
  and runtime resources at default and selected locations while retaining eligible
  exact completed-artifact cleanup beneath agent and state roots.
- AC-009: Validate protected-path aliases and custom XDG/credential locations;
  ambiguous paths hold mutation. Bind the complete protection context to prepared
  snapshots and invalidate changed contexts before effects.
- AC-010: Expose a private read-only native-cache path preflight that returns only
  mechanical path preconditions, never deletion authority. Native cache checks
  cannot bypass persistent-data overlaps or weaken raw Library protection.
- AC-011: New package-cache cleanup is limited to proven unused entries with a
  frozen native match set, reproducibility, offline-use and quiescence evidence.
  Broad pip/Go purges, Homebrew installed-version removal, browser profile deletion,
  model weights and development environments are not automatic cleanup.
- AC-012: System APT, temporary-file and journal maintenance remains read-only
  inspection and administrator guidance. Detect installed capabilities, including
  Ubuntu 24.04's lack of systemd-tmpfiles dry-run before systemd 256.
- AC-013: Age is a review hint, not safety evidence. Preserve unique diagnostic
  logs and recovery evidence; report holds without routine disposition questions.
- AC-014: Verify protections with disposable fixtures on macOS and Ubuntu 24.04;
  distinguish static, native filesystem, install and model-output evidence.

#### Negative Criteria

- NC-001: No scheduler, blanket cache/Docker deletion, automatic process stops,
  forced lock removal, system-storage deletion or automatic session deletion.
- NC-002: Age, names, missing open files or a user approval alone do not prove safety.
- NC-003: Do not embed personal paths, historical IDs or secret config contents.

#### Validation Method

Validate native invocation controls, catalog integration and source/install parity.

#### Test Method

Use disposable filesystem fixtures and mocked native responses on macOS and Linux;
exercise stale targets, mount boundaries, dependency holds and partial failure.

#### Evaluation Method

Keep static, installation, native trigger and comparative quality evidence separate;
unavailable native evidence is not a pass. Never test deletion on real user data.

<!-- /REQUIREMENT: REQ-103 -->

<!-- REQUIREMENT: REQ-104 status=active priority=P0 type=feature -->
### REQ-104: Native plugin lifecycle from local and remote marketplaces

#### User Story

Users need one install-plugins skill to install, update, inspect and remove
Codex and Claude plugins, including packaged skills, hooks and MCP definitions.

#### Acceptance Criteria

- AC-001: --local resolves the selected or current Git root and installs every
  installable local plugin, including working-tree source changes. List
  skipped remote entries without fetching them. Resolve
  the caller directory independently of the installed helper location; local
  selects the source repository, while installation remains user-level.
- AC-002: --remote accepts Git sources and optional refs, requiring named plugins
  or explicit --all. The selected host defaults to the executing agent.
- AC-003: Native managers own plugin files and registrations. Source hook templates
  and reviewed classifications generate complete host-specific hook declarations.
- AC-004: Preserve Codex heartbeat async timing and lifecycle cleanup; report its
  unsupported Claude capability explicitly. Exactly one completion arbiter remains.
- AC-005: Shared runtime owners resolve a verified native plugin installation,
  rejecting copied-path, forged, disabled, unsafe and ambiguous installations.
- AC-006: Automatic migration preserves owned copied files in private backups,
  checks quiescence and preimages, removes only exact owned registrations and
  retains unrelated configuration and all workflow state.
- AC-007: Repeated installation is idempotent. Update/remove use native operations;
  removal retains persistent data and never changes unselected plugin scope.
- AC-008: Report installation, hook trust, MCP authentication, reload and observed
  activation independently. Missing runtime evidence is never reported as passing.
  Preserve structured JSON on stdout and emit a concise operator summary on
  stderr for completed operations. Distinguish installed, updated, unchanged,
  inspected, removed and failed outcomes; successful package delivery explicitly
  leaves runtime activation unverified. Incomplete requested hook setup retains
  package success and nonzero exit. Application owners handle state migration.
  Local Codex installation and local-source update automatically coordinate
  preflight and verified application for explicitly trusted checkouts with
  matching application approval and declared support, even when unchanged.
  Preserve package outcomes on state failures and report them separately with
  a nonzero exit. Never accept arbitrary install commands or run this workflow
  for remote sources, inspection or removal.
- AC-009: Clean bootstrap uses native commands; existing installs can run the same
  self-contained helper from source. Remove the old shell entrypoint and its
  active callers without compatibility aliases after replacement qualification.
  Document exact local and remote commands for both hosts, prerequisites,
  source-name collisions, and the skills-only limits of npx skills.
- AC-010: Quiescence refusals expose bounded numeric process IDs and fixed match
  reasons without process arguments. Preserve the conservative migration gate.
  Local refusals provide a shell-quoted external-terminal command bound to the
  selected checkout and host homes when its source helper is available safely;
  otherwise explain why a command cannot be provided. Never point to a temporary
  snapshot or silently change a remote request to local. Session termination
  requires the explicit local Codex force mode below.
- AC-011: --force is valid only with --local and explicit --agent codex, from
  an external terminal. Before shutdown, validate source packages, migration
  ownership, copied/native conflicts and marketplace identity, and refuse pending
  recovery. Stop the selected managed daemon through its native command; then
  terminate only the current user's identified Codex processes and their proven
  child jobs, including sessions in other repositories. Recheck identities before
  TERM and bounded KILL escalation. Protect installer ancestors, unrelated
  processes and other users. Recheck ordinary quiescence and preflight before
  installation; new or ambiguous blockers still refuse. Force alone never trusts
  hooks or restarts sessions. Report shutdown separately from installation and warn that
  force interrupts active work. Default behavior remains non-terminating.

- AC-012: --trust-and-enable-hooks is explicit consent for the selected plugins'
  installed hook contents during default/local/remote installation or update.
  Reject it with check/remove before effects. Run it after verified installation,
  including unchanged packages. Omission preserves native review behavior.
- AC-013: Use supported native inventory and configuration controls, preserving
  unrelated hooks, global disabling and managed policy. Bind consent to selected
  host/home, plugin identities and verified contents; reject drift or incomplete
  inventory. Native hashes are never synthesized and trust is never bypassed.
  A same-version reinstall must use the current declarations and bundle even
  when Codex had the previous manifest cached. Verify edits to skill content
  and hook declarations separately with already loaded and fresh sessions.
- AC-014: Report installation, hook trust/enablement, reload and actual execution
  independently. A requested hook step that is blocked, unsupported or unverified
  returns nonzero without rolling back successful installation. Retain proven
  partial outcomes. Claude reports its native plugin enablement and policy limits
  without claiming Codex-style per-hook trust. A continuation never silently
  carries historical consent to changed source contents.

- AC-015: Before an agent defers installation because work is active, inspect
  the selected operation's actual mutation surfaces and each relevant consumer's
  resolved source, cache, pinned bundle, private environment and reload inputs.
  Activity alone is not a conflict. Proceed through the supported installer when
  those effects cannot affect frozen inputs or criterion-relevant behavior;
  otherwise identify the affected dependency, owner and safe boundary. Unknown
  dependencies require bounded inspection, not an unsupported safety claim.
  Preserve native ownership, copied-runtime migration quiescence, explicit force
  opt-in, hook trust and the separation of installation from activation.
  When checking heartbeat consumers, use the supported PID-only observation.
  Never expose process arguments or treat a match or its absence as proof of
  ownership, safe replacement or quiescence.
- AC-016: Explicit --pause-mcp on local Codex installation or registered local
  update can temporarily disable only an installed, approved application's
  declared MCP server after a busy preflight. Keep the app-server and other
  sessions running. The flag authorizes graceful shutdown of the exact
  verified idle server retained after refresh without a second prompt.
  Never terminate unrelated processes, broaden trust, bypass quiescence
  or fall back to force. Verify release through bounded application preflight
  retries before replacement. Restore the prior setting after safe outcomes,
  preserve concurrent edits and report unresolved recovery separately.
  Document that native refresh can reach other loaded threads and that a
  runtime may retain its old connection. An active Codex caller may hold the
  pause across one turn boundary. Report the pending retry distinctly and
  restore on a second safe refusal. Do not start a background installation.
- AC-017: After local Codex delivery, including an unchanged package, compare
  installed build and tool catalog with the calling session for participating
  trusted applications. On confirmed drift, request one native MCP refresh
  per operation and check again. Preserve unrelated sessions and report
  verified convergence, persistent drift, unsupported and unavailable evidence
  separately. Give fresh-session recovery steps when needed. Withhold refresh
  and restart guidance on unresolved application compatibility or recovery.

- AC-018: A trusted local application coordinator may explicitly join a
  single-package Codex install at the drain and activation boundaries.
  Bind the transaction to the selected host, source, server and content.
  Preserve pause ownership, read-only preflight, native verification and
  failure recovery. With --pause-mcp, default and explicit local installs
  automatically run the approved single application's fixed coordinator
  to stage, drain, upgrade with backup, activate and verify the runtime.
  Preserve the native result and report worker and pause outcomes.
  No arbitrary manifest command or automatic force fallback.

#### Negative Criteria

- NC-001: No duplicate global hook registration, hook trust without explicit
  scoped consent, credential publication, ambient source fallback or deletion of
  unrelated configuration.
- NC-002: No invented MCP services, cross-host state transfer or Claude heartbeat
  parity claim. Inspection/help do not mutate or grant installation authority.

#### Validation Method

Validate both manifests, source classification coverage, skill metadata and
canonical installed-owner checks against current host documentation.

#### Test Method

Use disposable native homes, local/Git fixtures, failure injection and sentinel
preservation. Cover source changes, ownership, rollback, hook semantics and MCPs.

#### Evaluation Method

Separate static, installation, authenticated fresh-session and output-quality
proof. Test the new skill independently; unavailable lanes remain explicit.

<!-- /REQUIREMENT: REQ-104 -->

<!-- REQUIREMENT: REQ-105 status=satisfied priority=P1 type=feature -->
### REQ-105: Repeatable repository plugin preparation and discovery aliases

#### User Story

Skill maintainers need repository-wide alignment to prepare native packaging
and the installed installer to consume another repository without a copied helper.

#### Acceptance Criteria

- AC-001: Writable repository-wide align-skill prepares missing Codex and Claude
  marketplace and plugin metadata, defaulting to one plugin per repository.
  Single-skill, restricted, remote and report-only scope never widens its writes.
- AC-002: Preserve existing package boundaries, identities, versions, custom
  metadata, hooks, MCP declarations and invocation policy. Standard new packages
  use portable skills/ layout; propose exact moves before restructuring others.
- AC-003: Preparation is deterministic and repeat runs change no bytes. Missing
  owner information and ambiguous/conflicting metadata require resolution;
  concurrent edits cannot be overwritten. Preparation never installs or activates.
- AC-004: Local installation and registered-local updates accept only validated
  contained discovery aliases beneath .agents/skills and .claude/skills. Required
  components cannot depend on aliases. Other unsafe links and special files fail.
- AC-005: Source integrity includes alias targets, while installed payload parity
  follows the host's verified layout. Migration/backup fingerprints remain strict;
  concurrent retargeting fails. Remote and force authority do not broaden.
- AC-006: Document globally installed skill invocation separately from the
  repository-specific bootstrap helper. Missing packaging points to align-skill.
- AC-007: With no action selected, the skill and helper default to local
  installation from the caller's current Git root on the executing host. Explicit
  actions remain authoritative; remote-only flags and force prerequisites remain
  strict, and non-repository callers fail without a source fallback.

#### Negative Criteria

- NC-001: No automatic skill relocation, compatibility wrappers, invented owner
  or license, implicit installation, hook trust or MCP execution.
- NC-002: No blanket symlink exclusion, skipped required resources or destructive
  repair of unrelated metadata and working-tree changes.

#### Validation Method

Validate generated manifests, changed skills, docs and the canonical pair.

#### Test Method

Use synthetic LinkedIn-layout and raw-skill repositories, disposable host homes,
unsafe-path negatives, concurrency injection, repair and byte-identical reruns.

#### Evaluation Method

Separate deterministic, native installation, triggering and quality evidence.

<!-- /REQUIREMENT: REQ-105 -->

<!-- REQUIREMENT: REQ-106 status=satisfied priority=P1 type=feature -->
### REQ-106: Review the intended change and verify the exact implementation

#### User Story

Developers and parent workflows need a local review that distinguishes reachable
regressions from intentional changes, pre-existing failures and incomplete proof.

#### Acceptance Criteria

- AC-001: Establish the problem, goal, accepted behavior, invariants and observable
  success before judging the solution. Distinguish accepted evidence from inference.
- AC-002: Identify the reviewed and tested versions for every result. Distinguish
  index, checkout, untracked inputs, branch endpoints and supplied patches. Detect
  drift and withhold conclusions that require an unavailable exact target.
- AC-003: Trace affected interfaces through unchanged callers, dependencies and
  consumers across projects. Verify real interactions and defect sensitivity.
  Assess supported APIs, configuration, persisted data, interruptions and recovery.
- AC-004: Research significant decisions and unfamiliar dependencies within existing
  authority. Compare viable alternatives consistently. Require measurements for
  performance conclusions. Challenge every material finding before reporting it.
- AC-005: Keep stable prioritized findings with expected behavior, evidence,
  attribution, impact, alternative, validation, independent fix safety and outcome.
  Preserve direct safe remediation with failing then passing proof. Implicit,
  report-only and nested reviews remain read-only and respect parent ownership.
- AC-006: Evaluate defect detection, false alarms, repair success, regressions,
  scope violations, duration and token use on repeatable positive and negative cases.

#### Negative Criteria

- NC-001: Never equate a green mock, another revision or a component-only result
  with verified integration. Never assign a speculative regression to a contributor.
- NC-002: No recursive orchestration, implicit staging, legacy shims, expanded
  permissions or approval based only on passing tests.

#### Validation Method

Check skill contracts, shared evaluator inputs, documentation and parent boundaries.

#### Test Method

Exercise both directions of index and checkout divergence, mocked and actual
interactions, clean controls and scoring with missing observations.

#### Evaluation Method

Compare independent grades on equivalent frozen cases. Distinguish deterministic
fixture checks from measured native reviewer behavior.

<!-- /REQUIREMENT: REQ-106 -->

<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD024 -->
