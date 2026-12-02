# Shared Direct Workflow Contract

Worktree owns the local Git transactions, locks, recovery and cleanup used by
`implement` and Agentic SDLC. Coordinators do not nest. `global-context-management`
owns context/continuity; `maintain-project-specs` owns requirements/design
interpretation and canonical publication. Global eligible root-user intent
maintenance is independent of workflow entry. Workers report spec gaps to the root.

Prepared execution can admit a proven active-task design correction through
private `prepare-design-revision` and `seal-design-revision`. The existing
classifier and counted dispatch supply authority; exact native terminations,
released leases and immutable retained-wave proof precede paired publication.
The semantic owner retains publication authority, while Worktree commits only
the validated pair with exact parent/tree crash recovery. Pending revisions
block new dispatch/replanning. Fresh impact and appended tasks replace the old
basis without rewriting failed work, original TDD or started task definitions.
See [the private recovery sequence](../../sdlc-prepare-execution/references/execution-plane.md).
Typed design, test, [source-input](source-revision.md) and
[mechanical validation](validation-revision.md) revisions
release proven-stopped worker slots at reconciliation. Validation revision keeps
its own counted classification and permits reviewed Python formatter output with
unchanged semantics, comments, criteria and protected inputs.
An explicit local-import-order correction permits only reviewed permutations of
unchanged imports at declared test-function entry points. It retains exact
formatter provenance, all other AST structure and comment attachment, and a bound
review of import-order effects; ordinary revisions still require exact AST equality.
The distinct same-task baseline owner requires entirely stopped global allocations
and a selected uncommitted, unadmitted wave with clean indexes. It journals a
baseline-only commit and exact worker fast-forwards, preserving task and criterion
identities and all candidate edits. Its typed lineage binds only the reviewed
HEAD and basis changes; publication grants no worker recovery or acceptance.
After sealing and reviewed replanning, fresh wave preparation automatically
[archives and retires superseded candidates](revision-retirement.md) before
reserving replacement capacity. Original failure evidence remains immutable.

## Content Digest Memoization

`workflow_state.digest` retains successful content-to-digest results only within
its Python process. Every call builds a detached snapshot of exact builtin
`dict` (exact string keys), `list`, `str`, `bool`, `int`, finite `float` and
`None` values, then produces a complete sorted compact JSON UTF-8 key. A miss
hashes the existing pretty JSON serialization, including its final newline,
from that same snapshot. It never reopens the caller's mutable object to compute
the miss; later mutation therefore cannot pair an earlier key with later bytes.
`stable` and persisted `write` bytes are unchanged.

Snapshot traversal permits at most 65,536 nodes, including keys and repeated
shared-container occurrences, and depth 64. It bounds scalar input units at
2 Mi units (string characters, conservative integer digits, 24 per float and
5 per boolean/null), with a 4,096-bit integer limit. These bounds limit the
detached copy and serialization work; they do not change supported digest input.
Unsupported/custom types, non-string keys, nonfinite numbers, cycles, budget
exhaustion and compact-key encoding failures use the original serializer and
retain its result or error behavior, including UTF-8 error positions.
Fallback runs at the original public call depth after internal exception
handlers have exited; cache-only recursion failures are not retained or attached
to the public exception context.
Memoization also requires conservative current call-stack headroom: at most
128 inspected frames and at least twice the snapshot depth limit plus 32 spare
frames below the interpreter recursion limit. Low limits, deep callers, or
unavailable/audit-denied frame inspection use the original serializer even when
a matching digest is retained, so a hit cannot mask its ambient recursion error.

Successful entries use least-recently-used eviction, at most 128 entries,
2 MiB per compact key and 8 MiB of retained key bytes in total. These are payload
bounds, not a process RSS limit: Python containers, digest strings and temporary
snapshots/serialization also consume memory. Failures are never retained.
The internal lock protects cache bookkeeping only. All file reads, evidence
checks, authority decisions, Git observations and workflow locks remain fresh;
cache hits grant no permission and perform no workflow transitions.

## Validation Producer Reconciliation

Validator finalization retries only transient lifecycle-lock acquisition. It
rechecks current coordinator authority and the exact target before sealing;
body effects and revoked authority are never retried as lock contention.
Exception persistence uses the still-held operation lock so a peer transition
cannot mask the original error or discard observed cleanup. It records no pass.

The private `reconcile-validation` owner accepts an exact orphan operation and
execution-owned termination observation only under counted `VALIDATION_DEFECT`
authority bound to the original operation bytes. Coordinator-observed native
producer termination, independent local child/process-group quiescence and
resource cleanup must all be retained and digest-bound. A free operation lock,
producer exit or zero container count alone is insufficient. Missing proof
retains the blocker; never infer termination from age or fabricate lost outcomes.

Reconciliation holds the exact operation and lifecycle locks, journals original
bytes and authority before projecting the trial as interrupted, and preserves
all attempts. Exact completed replay is read-only even after current authority
advances; partial replay still requires the original current target and pending
repair. Existing producer acceptance, changed evidence or foreign identity fails
closed. Normal same-plan helper-basis settlement and fresh validation must follow;
reconciliation never grants acceptance, delivery or a renewed repair allowance.

## Support-Source Repair Commits

When existing user authority covers necessary support-source repairs and their
local commits, the bound Implement coordinator may use private `seal-support-repair`
after affected writers are quiescent. First establish that authority from the accepted objective
and conversation; a matching constraint digest binds evidence but never creates
permission. Do not fabricate a root-turn receipt or reuse a closed root grant.
This is Worktree's local transaction owner within GCM's existing source-first
repair procedure, not a new repair, permission or budget workflow.
For SDLC, the coordinator sends `coordinator-request-support`; HQ allocates and
seals the source repair through `hq-allocate-support-repair` and
`hq-seal-support-repair`. Bundle packaging binds that HQ generation, while the
coordinator retains runtime adoption and product repair accounting.

Pass a `workflow/support-repair-candidate-v1` with operation ID, current objective
digest, accepted constraint index/digest, exact registered repair branch/head,
reviewed file hashes/modes, a private `context/` review path/digest and commit
message. The `workflow/support-repair-review-v1` binds the same head and file map,
passed code/security reviews and a nonempty list of executed validation checks.
Review scope includes every changed file. Unobserved qualification stays explicit
in the checks; it cannot be represented as passing evidence.

The run's source provenance identifies the owning skills repository. Allocate a
registered repair checkout there before edits, with explicit file claims. It may
be a different repository from the product. Product paths, symlinks, deletes,
unrelated dirt, stale evidence, foreign coordinators, active author/worker
operations, resource leases and competing claims block sealing. Quiescent
unfinished executions may repair their helpers without changing frozen history.
Use the shared repository lock and normal Git hooks; stage root `git add -A`
only after reviewed bytes and executable modes match. Preserve index timestamps
when previewing its tree. Journal the candidate tree and verify the real index.
Package the sealed repair through the supported installer's runtime-bundle mode;
ordinary run repairs never overwrite global installations. Explicit adoption
requires tests, compatibility review and quiescence, and never resumes pause.

Interrupted operations recover only the journaled clean direct child, with the
exact parent, tree, message and committed file hashes/modes; replay never creates
a second commit. Product checkpoints, objective history, repair counters and
standalone root-commit receipt rules remain unchanged. Preserve ambiguous or
failed evidence and reconcile before retry. After the scoped installer runs,
observe a fresh installed invocation before relying on the repair.

Git content checks stream every line through the shared sensitive-text matcher.
The aggregate diff is not retained or truncated. Invalid UTF-8 and lines over
4 MiB fail closed; successful exit, complete streams and proven local process
quiescence remain prerequisites for accepting the result.

## Helper-only recovery of a blocked task

The classifier's typed `capture-suspended-recurrence` and
`capture-reviewed-worker-failure` owners may call
`workflow_support_revision.stopped_failure_context` under its existing project,
execution and repair locks. This read-only helper validates the sole remaining
stopped task, the exact current immutable assignment/basis/blocked receipt and observed
native termination, released runtime leases, quiescent evaluators, Git identities,
write claims and retained candidate. A changed helper closure requires the exact
passing `workflow/support-helper-review-v1` review. Unchanged helpers consume no
review; non-helper drift always fails. The returned
`workflow/stopped-failure-context-v1` proof binds the observed state, candidate,
review and delta digests while retaining the old selected basis. Passing it back
as `admitted` revalidates the entire frozen proof at classification and dispatch.
The reader publishes no state and grants no recovery, acceptance or worker
authority. Historical proof cannot reactivate a stopped worker. Causal recurrence,
ancestor lineage, immutable accounting and parent restoration remain with the
classifier; normal helper adoption and fresh recovery retain all their checks.
The authorized wrapper delegates to `observe_stopped_failure_context`, a pure
reader also used beneath exact pre-claim recovery authorization. Observation never
impersonates the coordinator or supplies authority to mutate an execution.

When the old installed closure cannot represent a confirmed support defect,
preserve the old checkpoint, failed observation, candidate and complete repair
history. Qualify source and a quiescent scoped install, then capture and count the
defect through the repaired typed owner before worker or product effects. Keep
the old selected basis and the explicitly reviewed helper delta. Report this
source-first bootstrap honestly; never backdate charging or borrow another
issue's allowance. Normal helper adoption and fresh preflight-only recovery may
qualify the support correction; an honest blocked result retains the unresolved
product. Independent intake and causal completion precede another issue's fresh
capture and recovery. No completed support dispatch grants later adoption.

### Candidate-test recovery

The private `workflow_candidate_tests.candidate_test_context` reader accepts one
to 32 unique repository-relative paths inside the exact stopped assignment's
write claims. It requires the normal current helper closure and exact blocked
receipt, native termination, released leases and quiescent evaluators. It binds
the selected assignment and whole candidate, admitted base, and before/after
source hashes and Git executable modes in `workflow/candidate-test-context-v1`.
The classifier persists that proof with its typed candidate-test event and
rechecks it at capture, classification and counted dispatch.

Initial eligible source is Python `test_*.py` or `*_test.py` beneath `test` or
`tests`, or JavaScript/TypeScript `*.test.*`/`*.spec.*` source. Each path is bounded
to 1024 UTF-8 bytes and each file to 1 MiB. Require changed or newly added regular
single-link UTF-8 text. Reject unchanged/deleted paths, symlinks, executable-mode
changes, hidden index flags, frozen harnesses, declared input claims, fixtures,
contracts, configuration, specifications and instructions. File naming establishes
only mechanical eligibility; diagnosis and review still establish test semantics.
Frozen acceptance and baseline-oracle revisions keep their existing owner.

For `TEST_DEFECT` routed to `sdlc-tdd` in `candidate_test_repair` mode, the normal
worker recovery authority carries the immutable candidate proof. Worktree checks
it before publishing recovery authorization and again after exact authorization
validation but before claiming a fresh native identity. These readers publish
nothing and grant no worker authority on their own. After claim, historical repair
observation validates the charged dispatch and worker ownership without comparing
legitimate edits to pre-repair bytes. The exact test-only brief and subsequent
review preserve scope; original acceptance and delivery gates remain mandatory.

The shared classifier allows sixteen suspended contexts with bounded serialized
state; this is resource capacity, never an issue budget. All parents and ten-per-
issue lifetime spend remain intact. A capacity refusal grants no completion,
reordering, false classification or renewed allowance.

### Sensitive-text screening

Source and evidence screening distinguishes a narrowly recognized symbolic field
reference from a credential value. The exact case-sensitive OAuth `client_secret`
field from [RFC 6749](https://www.rfc-editor.org/rfc/rfc6749.html#section-2.3.1)
may appear unquoted after a secret-category colon label when immediately followed
by an explicit `plus` field-list continuation: optional `future`, a bounded
snake_case field name, and punctuation. Equals assignments, quoted values,
standalone names, identifier variants and arbitrary secret-like names remain
rejected. Every later assignment is still checked, and fixed key/provider/host
patterns retain precedence. This heuristic grants no file, fixture, schema or
baseline exemption. Native hook screening uses the same narrow recognition while
retaining its distinct provider patterns. Installed parity and actual guarded
operation remain separate evidence.

When a proven support-helper defect blocks the sole remaining unadmitted task,
the private `authorize-support-recovery` transition consumes an already counted
`VALIDATION_DEFECT` repair. It requires the exact old immutable basis, assignment
and blocked worker receipt; coordinator-observed native termination; released
runtime leases and quiescent evaluators; and a passing, exact helper-closure
review in run `context/`. Other active or reserved tasks and ready peers in this
wave remain denied. Unallocated future-wave declarations keep their ordinary
planning and dispatch owners.

The reviewed multi-task extension binds `workflow/remaining-exclusive-v1` to the
complete wave partition and every finished, ordinarily admitted peer. Each peer
retains its original selected assignment, result, admission, acceptance and
termination evidence. Diagnostic, failed-qualification and helper-adoption owners
share this observation. Historical verification uses frozen owner records without
requiring the peer checkout or treating its old basis as current worker authority.
Normal integration may consume the exact peer proof only through a complete
published helper-only chain ending at the current basis, with every non-helper
field unchanged. Missing, unrelated or altered proof fails; there is no general
historical acceptance fallback. Fresh target acceptance, ordinary admission,
aggregate validation and cleanup remain mandatory. Eight real-Git cases and
existing helper/classifier regressions qualify this source extension, including
exact interrupted-publication replay and inherited-obligation restoration. Native
identity, termination, readiness and selected diagnostic inputs are synthetic in
these fixtures; installation and actual continuation remain separate evidence.
Historical single-task receipts remain unchanged.

The old basis is authenticated through that exact blocked receipt and its
assignment, independently of optional checkpoint fingerprint projections.

Historical retained-wave verification checks runtime release for each retained
assignment. Leases belonging to another current wave or slice do not invalidate
that immutable proof. Current admission, retirement and completion retain their
existing run-wide resource guards.

The review uses `workflow/support-helper-review-v1`. Only reviewed Worktree or
classifier helper identities and the exact existing selected-catalog
`sdlc-implement-plan/SKILL.md` workflow instruction may change. That instruction
must already exist in the old basis and cannot be added or deleted. No additional
owner's skill instruction or product `AGENTS.md` gains this permission. Objective, source/specification inputs,
plan, claims, acceptance/UAT policy, integration identity and candidate bytes stay
unchanged. Partial installs, foreign owners, changed criteria and candidate drift
fail before recovery. This operation grants no new authority or repair budget.

The owner retains old files and appends a `workflow/support-helper-revision-v1`
receipt, replacement immutable assignment, and `workflow/current-assignment-v1`
pointer. A journaled `helper_revision_pending` task state fences the old session
before publishing either current pointer. Exact interrupted publication replays
without replacing evidence. Normal `task-recover` performs the fresh native claim,
rechecks the unchanged candidate, and increments the existing attempt history.
The worker reruns the original acceptance; a helper revision is never a passing
product result. Subsequent result ingestion, admission, integration and completion
keep their ordinary owners. Source installation, local regression evidence and
observed native continuation remain separate claims.

If the admitted helper introduces a proven regression before original-oracle
replay, the classifier may complete that spent repair as `failed_verification`.
Use a private `workflow/support-helper-qualification-failure-v1` record under
run `evidence/`: exact execution/wave/task, dispatch, selected helper revision,
new blocked receipt, `original_oracle_status: not_run`,
`reason: introduced_helper_regression`, `causality: proven`, a nonempty
`changed_helpers` subset of the immutable review, and `regression_evidence` with
its canonical JSON `regression_evidence_sha256`. The evidence reference belongs
to run `context/` or `evidence/`; retain bounded causal observations, never raw
secrets or unbounded logs. The review's before/after identities remain exact.

`verify_failed_qualification` requires a fresh claimed and coordinator-observed
stopped attempt, its ingested blocked result, released resources, no acceptance
reservation for that attempt, and unchanged candidate/Git identities. It runs
under project/execution/repair locks. Completion freezes the admitted proof;
replay checks those immutable records without requiring later work to remain at
the old candidate. Changed proof or replay accounting is denied. This outcome
does not assert that the original failure recurred or that product acceptance
passed. It preserves all parents, invalidations and lifetime counts. Correcting
the remedy requires a new diagnosis, hypothesis and counted attempt for the same
issue, followed by another reviewed helper revision and fresh native recovery.

When corrected installed helpers differ from that stopped assignment's basis,
`capture-worker-failure` accepts `evidence_digests.helper_qualification` containing
the exact immutable completion `sha256:` identity. Worktree derives the selected
revision and rechecks the completed qualification, current blocked receipt,
termination, candidate and released resources. Only the helper closure defined
above may differ, including replacement of its exact worker workflow instruction;
all objective, specification, plan, product instruction, policy and acceptance
inputs remain exact. This observation does not approve instruction changes.
The event retains the
selected old basis and derives `evidence_digests.helper_delta` from the observed
before/after map. The checkpoint must bind that same selected basis.

This is diagnostic intake for the same lifetime issue, not approval of changed
helper bytes. Capture, classification and dispatch recheck the evidence and
observed delta; later drift, changed issue or candidate, stale completion and
oracle reservations fail closed. It does not publish a basis or assignment,
renew allowances, resume parents or authorize worker effects. The ordinary
`authorize-support-recovery` review must still approve the complete actual delta
before fresh recovery can run. Ordinary assignment verification is unchanged.

## Accepted objectives and bindings

Canonical public entry is `$implement [request]` or `$sdlc-start [objective]`.
Bare invocation consumes the current unambiguous plan or this session's recorded
active binding. SDLC public intake always binds HQ separately from its native
coordinator. `continue [project-folder]` defaults to the current project and
requires no session identifier. Its [continuation owner](session-renewal.md)
reconnects healthy execution or admits a recovery-only successor. Implement keeps
its existing coordinator intake and quiescent cross-session continuation.
Help is read-only. Old workspace/file/integrate/remove commands have no aliases.
Resolve ambiguity with readable project/objective descriptions.

Private `workflow_intake.py --owner implement|agentic-sdlc` provides `accept`,
`observe`, `continue`, `fence`, `refinement-ready`, `settle-objective`, `complete`,
`retire-fenced-waves`, `resume-replanned` and `cancel-complete`. These are internal
transitions, not additional public skill commands. `accept` takes the exact project
and an owner-private normalized candidate. Implement material steering uses
`--revise`; the bound SDLC coordinator uses private `coordinator-revise`. HQ
relays steering and never impersonates the execution coordinator.

The normalized objective has exactly outcome (text), scope, constraints,
acceptance_criteria, clarifications (lists of text), and provenance (kind
`direct_request`, `current_plan` or `steering`, plus `source_sha256`). No raw turns
or prompt-history archive is retained. Objective snapshots are immutable
`objectives/rNNNN.json`; `workflow/accepted-objective-v3` selects adjacent revisions
with content/semantic digests and parent ancestry. `workflow/run-v4` owns the run.

State lives under `<agent-home>/implement/` or `<agent-home>/sdlc-runs/`, outside Git.
`bindings/<native-session-sha256>.json` uses `workflow/session-binding-v1` and names
one exact run. `active-run.json` selects a project run but never grants ownership.
`active.lock` is the coordinator ownership projection. Session-start observation
may restore a recorded binding; it cannot select a sole active run or dispatch work.
Implement transfers coordinator ownership only through explicit quiescent
continuation. SDLC uses [HQ continuation](session-renewal.md): rebind HQ without
changing a healthy coordinator or its workers; replace only observed incapable
execution through one reserved launch, observed target and private recovery claim.
Native identity is never a caller-authored token. Recovery preserves accepted
intent, original effects, outer ownership and lifetime repair accounting.

## Immutable execution basis

Before dispatch, settle every statement's spec impact through the shared spec owner.
For a sealed candidate design revision, private `settle-objective --execution
EXECUTION` selects that registered candidate's canonical pair. Omission selects
the aggregate; unknown or foreign selections fail without fallback. Execution-bound
replanning, wave admission, validation reviews, canonical checkpoints and helper
reviews verify impact against their explicit candidate. Never settle the unchanged
aggregate and treat that receipt as proof for a changed candidate.
An interrupted authoring checkpoint may observe its saved basis across a pending
HEAD update only after the checkpoint owner proves its exact journaled clean
direct-child commit. Ordinary basis reads retain strict HEAD verification.
Contract changes map requirement/design IDs; execution-only and justified no-effect
outcomes remain distinct. No-impact work with no specs does not create documents.
Implement first calls private `prepare-specs` to allocate its sole integration
checkout from the accepted source. This pre-plan state has no execution basis,
waves or assignments. Paired publication requires the accepted objective digest
and no basis digest. After staging new canonical files and settling impact,
`prepare` verifies the paired-publisher receipt, journals and commits only the
canonical pair, then freezes the plan/basis and creates waves. Canonical specs
are implicit committed inputs; ignored or uncommitted source specs cannot be
excluded by a dependency declaration. Source HEAD and unrelated dirt are retained.
An interrupted allocation retries `prepare-specs`; an interrupted initial spec
commit retries the same `prepare` and recovers only its exact direct-child tree.
Prepared execution publishes canonical specs only at its registered integration
checkout and expected revision. After delivery, use the delivered checkout. Stale
or conflicting publication fails without blocking unrelated tools or session exit. The paired
publisher checks an explicit Git-common scope registry and the native coordinator,
accepted objective/basis digests, quiescence and expected document revisions. Use
`--expected-objective-sha256` and `--expected-basis-sha256` during prepared execution;
receipts retain that witness. Ordinary maintenance without a registered workflow
uses its existing document transaction.

After every wave is satisfied, private `checkpoint-authoring --run-dir PATH
--execution ID --operation-id ID --message SUBJECT` commits a paired canonical
publication with current no-effect/retain-plan review and execution basis. It
requires quiescent workers, validators and runtime leases, rejects unrelated dirt,
and binds exact publication, objective, Git parent/tree and bytes. The journal
recovers only its exact clean direct child. Receipts remain immutable; the
coordinator stays integrated. During counted repair, complete remediation before
checkpointing and run it before the first revalidation gate; no allowance resets.
Private `validate-candidate --run-dir PATH --execution ID` independently runs the
frozen combined checks on the current candidate. It preserves original wave
receipts and requires fresh passing evidence before final sealing after a
checkpoint. Final phase gates, sealing and promotion retain their existing owners.

An active factory publishes at the aggregate with no execution-basis selector;
`checkpoint-authoring` cannot replace that boundary. For completed candidates,
use the [evidence-only cohort owner](factory-evidence.md) when its exact scope
applies. Other changes retain the existing source or material-revision owners.

Lock plans under `plans/FEAT-NNN.plan.vN.md` with a sibling `.lock`. Use heading
`# FEAT-NNN Plan vN`, stable positive canonical `TASK-NNN` IDs in increasing numeric
order, Requirements (or `none` for
no-impact work), Goal, Depends on, Write claims, Conflict domains, Validation, Done
criteria and Rollback or stop conditions. Fresh plans start at `TASK-001` with
contiguous IDs. Ordinary future replanning may leave gaps only subject to its
existing history and resource guards: preserve started definitions and every
retained acceptance policy; remove only resource-free future waves. Allocate new
replacement identities above the prior maximum, never renumber history or fill
gaps with dummy tasks. A new consumer must require its new producer's criterion
and task dependency. Post-evaluation corrections remain append-only. A distinct
post-seal replan creates a fresh basis for the reviewed current helper closure
after ordinary quiescence checks; historical assignments, seals and repair gates
remain immutable. Claims are exact/prefix repo-relative
paths. Unknown ownership serializes scheduling. SDLC keeps its existing requirement
traceability and TDD responsibilities.

Task headings are exactly `### TASK-NNN`. Each top-level `- Label:` occurs
once; indent continuation text, nested bullets and fenced examples under it.
Complete field bodies survive assignment serialization. List fields use
comma/semicolon separators even when wrapped across lines. Empty or duplicate
fields and malformed task headings are rejected, and a following plan heading
ends the task's fields.

`prepared-bases/FEAT-NNN.json` freezes the actual committed Git base.
Candidate capacity admission precedes its first publication. A capacity or claim
denial leaves no new frozen base. Retain any old stranded record; never edit it
directly or relax source-drift checks. The native coordinator can explicitly use
`retire-unadmitted-preparation --run-dir PATH --execution ID --expected-base-sha256 SHA`
to archive its exact bytes and remove only that unadmitted selector. This requires
quiescent writers and released runtime leases, with no execution, basis, epoch
binding, delivery, Git resource or resource reservation for that execution.
An interrupted retirement fences preparation until exact replay finishes. Its
receipt never removes a subsequently created base. Normal preparation then uses
the current accepted source; original failed evidence and repair counts remain.
`bases/FEAT-NNN/<sha256>.json` freezes objective revision, spec receipt, locked plan,
base, effective instruction/helper identities, run ownership, assignments and
validation requirements. An atomic pointer selects the current immutable basis.
Assignments/results include its digest. Dispatch, admission, integration and
promotion reject stale bases. Historical evidence remains bound to its old basis.

Execute the retained committed input in an owned checkout allocated before
repository writes. Detached/unborn starts fail. Human working files and indexes
remain independent. Optional private `workflow/input-dependencies-v1`
declarations bind shared reads to the retained commit; supplied stale or
incomplete declarations fail. Never copy uncommitted human content. See
[automatic projects](automatic-projects.md) for supported starts, claim expansion
and the unchanged public invocation surface.

Declarations are archived immutably at `input-declarations/<sha256>.json`.
`input-dependencies.json` selects the current declaration; each frozen execution
basis records its archive digest in `input_dependencies_sha256`. Verification
reads that archive, never the mutable current selector. A missing archive fails
explicitly and is not reconstructed from a later declaration. Replacing inputs
after basis freeze requires accepted fenced steering and quiescent writers;
new shared reads and writes cannot overlap original-source dirt.

## Scheduling and native worker ownership

The shared execution and native dispatch owners use the canonical
[execution health and timing contract](execution-health.md). Assignment v4 and
launch v4 bind progress-aware observations with no healthy-work duration expiry.
Unknown health preserves ownership; cancellation, confirmed failure, scope and
resource safety still enforce. Direct heartbeats target 30 seconds without
background impersonation. Timings describe observed work and never authorize
termination or acceptance.

`workflow_transition.py prepare` uses one integration checkout for Implement;
activated SDLC factories use isolated candidates for independent slices. Workers
receive fresh task worktrees. The deterministic ready queue operates inside each
candidate's frozen dependency wave, sharing one run-wide admission ledger.
Freeze independent worker, wave-task and retained-worktree limits before allocation
(SDLC defaults 8, 16 and 32; Implement 4, 8 and 16). See the
[software factory contract](software-factory.md) for activation, epochs,
execution-scoped phases and aggregate publication. Fresh native observations constrain launches; zero waits, while
unknown capacity permits at most one worker including existing active workers.
See [wave policy and acceptance](worker-waves.md) for the canonical contract.

Command checks may project complete stdout JSON lines into diagnostic records
only after local process-group quiescence. Capture is limited to 256 KiB,
256 lines, 64 KiB per line and JSON depth 16. Each record retains its one-based
line ordinal, an optional exact signed 32-bit integer `exit_code`, and optional
`status`/`outcome` values from `passed`, `failed`, `skipped`, `not-run`,
`unavailable` or `cancelled`. Inventory lines without these fields retain only
their ordinal. Arbitrary names, keys and nested values never enter receipts.
Duplicate keys at any depth, invalid UTF-8/JSON/framing, unsupported projected
values and exceeded bounds discard the entire projection with a fixed unavailable
reason. Empty output is unavailable; final LF is optional and CRLF is accepted.
No raw capture is exported in success or exception observations. Projection never
changes command exit semantics, acceptance outcomes or complete stream hashes and
counts; it grants no execution, retry or acceptance authority. Mapping an ordinal
to a frozen driver requires independently established complete framing and order.
Historical receipts are immutable and cannot be backfilled from later trials.

`wave-prepare` allocates free slots. `task-arm` returns a canonical `launch`
envelope from `workflow_worker_contract.py`: assignment/basis, exact cwd,
fresh assignment-only context, prompt, heartbeat phases, liveness limits, raw
runtime-resource command arguments, structured `claim_command`, native session
binding and output-schema path/digest. Factory dispatch reserves and observes a
fresh native session first, arms it with that exact hash, then immediately delivers
the returned envelope. Recovery uses the same reservation owner. The ordinary
sequential CLI cannot supply identity-first factory admission and fails clearly.
Prepare the handoff and verify native capacity before arming; defer unrelated
observations until after dispatch. Repeating `task-arm` never resets its clock.
Configure the native host for a fresh context; a prompt saying “fresh” does not
establish it. Adapters launch, monitor, interrupt and observe native termination;
they do not recreate prompts, result policy or scheduling. Native `task-start`,
heartbeat and watch establish task ownership.

Before arming, verify the available native tools can create fresh context,
establish the assigned command directory and honor required support permissions.
After admission, verify every returned support path is covered before spawning;
the capability precheck never substitutes for that admission.
A spawn-level cwd parameter is not required when the supported execution tool
sets each command's actual working directory explicitly. Use `scope_cwd` for
startup, recovery, heartbeats and ordinary work; frozen validation commands use
their separately declared Git-root cwd. Startup and heartbeat owners verify the
actual command cwd. Use absolute scoped paths for product edits and read the effective
instructions for the assigned project before editing. Do not rely on the
parent agent's default directory or instruction discovery.

Existing inherited permissions may already cover the assigned scope and every
`support_write_roots` entry. Verify effective coverage and preserve sandbox and
approval policy; no additional grant or spawn parameter is needed in that case.
Codex documents [inherited subagent permissions](https://learn.chatgpt.com/docs/agent-configuration/subagents#approvals-and-sandbox-controls).
Missing spawn setters alone do not make native tools unavailable. Use the
sequential CLI only when the native path cannot meet these requirements and the
host supports that fallback. Preserve any executed launch failure and follow
the existing failure and requeue/recovery owners before another attempt.

Both coordinators use the shared stop-before-repair worker boundary. An
unexpected failed check or blocking review finding returns preserved evidence
and a blocked result before any repair or rerun. Only negative outcomes declared
in immutable assignment validation before execution are expected feedback.
Required safe teardown and lease release remain allowed. The owning coordinator
classifies and authorizes recovery or replanning; workers cannot relabel failures
or erase them with a later successful check.

Optional read-only discovery misses are informational when the assignment
does not require the path or result. Retain diagnostics and inspect existing
paths within the same scope; never infer a check passed from discovery output.
A rejected context-observer argument may be corrected only before execution,
using the actual tool schema, with no product, validation, runtime or workflow
operation run. Required missing evidence, failed checks, authority denials and
uncertain effects still block; this does not authorize a failed-check retry.

Before actions with known access prerequisites, both worker envelopes direct
agents to supported tools and native approval mechanisms. An approval request
does not grant access, a denial remains a policy/authority stop, and an
unexpected failed check or runtime operation still requires the blocked
handoff. Recovery uses
the existing shared engine with a stopped predecessor, released runtime,
unchanged assignment and fresh identity; it never grants permission itself.

Workers return complete structured evidence and spec gaps without committing.
After independently observing native termination, the coordinator stores that
observation and the complete result in bounded owner-private JSON files. Invoke
`task-result --result <payload> --termination <observation>` with the exact
run/execution/wave/task. The shared owner validates every field, identity, basis
and attempt before writing an immutable `workflow/worker-result-receipt-v1`.
Its response supplies `receipt_path`, `receipt_sha256` and `worker_status`.
An implemented receipt enters `task-finish --receipt <receipt_path>
--termination <observation> --message <message>`. A `verified_no_change` proposal
first requires independent `validate-target --task <task>` acceptance at its exact
clean base; finish creates no commit and needs no message. Projected summary,
validation and review flags are unsupported. Finish binds the native receipt and
Git proof into the tagged `workflow/worker-result-v4`.
Then use `task-admit` and `wave-refill`. A result file, Git worktree lock or an
agent's own “done” statement does not prove writer quiescence or test success.

Receipts are immutable per task attempt. Exact ingestion replays work after
finish; changed replays conflict. Current operations authorize the current
coordinator while historical receipts retain their original issuer and evidence.
Before prepare/refill, arm and first start, current blocked or replan receipts
stop new dispatch. Running peers may heartbeat, replay start, finish and admit;
the full-wave integration barrier remains. Recovery and replanning stay with
their existing owners. Completed and specification-gap results cannot renew a
worker attempt through recovery.

Blocked SDLC recovery requires an active counted localized dispatch for that
exact worker-result receipt, integration commit and current fingerprints. The
failure event's `evidence_digests.worker_result` is `sha256:` followed by the
canonical `receipt_sha256` returned by `task-result`, not the raw file hash.
Allowed same-assignment routes are `IMPLEMENTATION_DEFECT` or
`ENVIRONMENT_DEFECT` with `existing_task_attempt`, and `VALIDATION_DEFECT` routed
to `sdlc-validate-codes`. Other classifications use their owning revision route.
`workflow/recovery-authorization-v2` binds this repair authority and blocked
receipt. Both authorization and ownership transfer verify the binding; a changed
failure, completed dispatch or stale target rejects recovery before task mutation.
Redeeming an already counted dispatch does not count another repair attempt.
An interrupted worker with no result and ordinary Implement recovery retain
their existing contracts. Old authorization schemas fail without migration.

Authorized recovery returns a launch envelope from the same builder. If a host
allocates native identity only when creating an agent, first create a fresh idle
agent that performs no task work, obtain its identity, authorize recovery after
observing the prior worker's termination, and send the returned envelope. It
contains the exact recovery command and expected attempt. Recovery authorizations
are immutable per task, attempt and issuing coordinator; a successor needs its
own authorization and fresh termination observation. Preserve prior receipts
and reject an obsolete issuer's authorization without overwriting it.

All native adapters consume the existing `task-arm` or `authorize-recovery` CLI
admission, which validates the selected home, owner-root layout, current
coordinator binding, project context/manifest and canonical assignment before
native launch. Existing arm/recovery checks still enforce basis, worktree and
attempt identity. Do not substitute a pure internal launch-builder result for
this admission. The `worker-launch-v4` envelope declares `support_write_roots`:
the registered project-state directory, plus the selected home's
`workflow-resources` directory for runtime tasks or recovery. Recovery needs
the lease-store lock even without a runtime conflict domain.

The coordinator prepares missing lease storage after owner checks, under the
existing project lock. Both sequential host adapters use documented `--add-dir`
directories; no native config, approval, sandbox or launch-mode override is
introduced. Complete admission before spawning. Native parallel adapters must
verify the same admitted roots are covered, including by inherited grants,
or report unavailable capability.
The directory grants include sibling runs and active pointers within one
project and other leases in the shared resource store. Helper ownership,
assignment and resource checks enforce finer authority; unrelated edits remain
forbidden. Keep the project lock and its ordering unchanged. Atomic lease
replacement requires directory access, not only access to the final JSON file.
See the [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)
and [Claude CLI reference](https://code.claude.com/docs/en/cli-reference).

The worker result schema uses the native provider's supported output subset.
Local validation remains authoritative: implemented, verified_no_change and blocked results require
no spec gaps, replan results require at least one, and each requirement/design ID list must be
typed and unique. Unsupported conditional and uniqueness schema keywords are
not sent to the provider. A failed native process preserves its nonzero exit;
known schema rejection produces a fixed diagnostic without reflecting stderr.

Workers return `implemented` only after assigned work, validation and review
complete. A non-specification failure that leaves work or validation incomplete
returns `blocked`, with honest evidence and no invented specification gap. After
validating every result field, the sequential dispatcher stops later assignments
and returns exit 2, `WORKER_BLOCKED`, and the validated `worker_result` in its error
response. This evidence never enters the normal success result list. The
coordinator observes termination and owns diagnosis and authorized routing;
blocked work must not enter `task-finish`, admission or integration. The result
does not authorize an automatic retry or change existing budgets.
The sequential adapter similarly stops on `replan_required`, returning
`WORKER_REPLAN_REQUIRED` with validated evidence. Both native paths still ingest
the full result through `task-result`; neither adapter can bypass the receipt.

Before `task-start`, a zero-exit worker with exact `PENDING_START` state may
preserve validated blocked/replan output as diagnostic-only `prestart_result`.
The dispatcher still returns `WORKER_FAILED` and stops later tasks. Both input
and canonical result are capped at 64 KiB; identity, schema and sensitive-content
guards apply. Invalid, oversized or implemented output returns a fixed reason
without a payload. Terminal liveness and nonzero-exit failures take precedence.
This field is never `worker_result` and grants no receipt, completion, recovery
or replanning authority; the coordinator diagnoses the observed failure.

Coordinator-owned immutable termination observations use
`workflow/worker-termination-v1`: assignment digest, worker session hash, observer
session hash, native handle, terminated status and actual observation. Deterministic
tests label synthetic observations explicitly and cannot certify native execution.

All workers in a wave retain the same base. Admit results only after validating
worker/assignment identity, basis, ancestry, changed paths, evidence and quiescence.
Integrate in stable task order only after the full wave is admitted; run combined
validation and alignment before delivery. Slot refill does not remove that barrier.

Paths, lockfiles, generated outputs, ports, databases and shared runtime targets
are conflict domains. A shared live target also requires a declared `runtime:<id>`
conflict domain and `runtime-acquire` on the exact assignment. Runtime consumers
verify the exact active lease. Native workers may use `runtime-verify`; the outer
verifier uses the shared read-only validator and consumption guard. Acquire,
consume and release take the resource-use lock before short run/resource state
locks; consumers retain only the use lock during synchronous actions, preserving
heartbeat/status progress. No consumer impersonates or acquires for the worker.
The worker holds the lease through the whole live sequence and owned teardown,
then releases it before completion, or the
coordinator releases it with exact termination evidence. Independent nonconflicting
work can continue. Leases are private under `<agent-home>/workflow-resources/`.

## Steering, cancellation and recovery

Root-user steering uses the same statement-level specification extraction and
canonical reconciliation as other prompts. Status, questions and execution-only
instructions do not invent specification changes. Accepted material revisions
and cancellation additionally fence dispatch/promotion first. Stop
affected native writers and use `worker-reconcile` with their termination
observations. Reconciliation preserves work/results under the old basis and grants
no admission. Retire incomplete affected waves, preserve earlier evidence, settle
current spec impact, and replan affected work. Historical superseded tasks cannot
satisfy dependencies of new tasks. Lift steering only with `resume-replanned` after
current-basis verification of unfinished non-deferred executions. Before
retirement or resume, verify each deferred coordinator with the immutable
deferral owner. Keep its waves, historical basis, issue/control evidence and
retained worktrees unchanged; do not interpret stopped historical membership as
a live writer or as current execution authority. Missing or damaged proof still
blocks, as do live writers and active runtime/evaluator resources. Cancellation
reports retained effects/resources and never rolls back delivered commits.

Resume journals at known supported checkpoints. Do not overwrite immutable evidence,
force-remove dirty trees or infer stopped writers. Old schemas, persistent-lane
ownership markers and obsolete state are unsupported and remain untouched.

## Delivery

Both coordinators allocate an execution outer on supported default, feature and
linked-checkout starts. Inner execution fast-forwards that stable outer. Final
aggregation chooses the current human non-default branch, or creates an owned
delivery checkout from the fresh remote default. Reconcile the workflow delta
against that destination using the original input, then validate the exact
combined tree and runtime version. Destination movement requires new validation;
human commits and publication remain free until the brief guarded promotion.
Dirty final destinations remain pending. An existing manual parent remains its
own lifecycle. See [automatic projects](automatic-projects.md) for generations,
crash recovery and exact original-folder continuation.

SDLC retains remote Git prerequisites, phase gates, remediation budgets, managed
outer-worktree leases, UAT and exact-commit remote-action authorization. Post-promotion
documentation assessment is read-only; drift starts a corrective run. Local delivery
never authorizes a push, PR, merge or publication.

Report deterministic tests, installed hooks, fresh native-agent execution and live
application evidence separately. Unavailable runtime checks remain NOT_RUN/PARTIAL;
fixture intervention cannot establish a workflow pass.

The read-only `observe_pending_revision` helper validates an existing pending
design revision for independent classifier evidence. It checks current objective,
plan/basis, active counted design authority, immutable preparation and retained
termination/reconciliation proofs, exact integration registration and quiescence.
It never adopts a coordinator session or writes workflow state. Mutating prepare,
seal and reconciliation owners continue to require the bound coordinator.

## Document programs

Use [document delivery](document-delivery.md) for portable source coverage,
phase barriers, slice identity, bounded retention and conditional protected merge.
The same execution primitives serve ordinary singleton Implement and SDLC slices.

Combined-wave success requires the producer receipt from `validate-target`,
passed to `wave-complete --receipt`. Free-form success evidence is rejected.
Changed and no-change results share the full-wave admission, validation and
non-forced cleanup barrier. Historical completion verifies its original receipt.

## SDLC Statistics

`statistics.md` defines source-bound architectural inventory, optional task
reporting metadata and owner-observed attempt history. The existing SDLC status
branch uses the shared projector; Implement status is unchanged. Statistics are
private observations and never scheduling, acceptance or repair authority.
