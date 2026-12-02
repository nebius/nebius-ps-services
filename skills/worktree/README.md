# Worktree

SDLC public `continue [project-folder]` binds HQ and reconnects or replaces a
separate coordinator through local owner journals. The folder defaults to the
current project; users need no session identifier. See [session recovery](references/session-renewal.md).
New execution plans freeze separate task, common wave and final checks using
validation-plan-v3. This permits component waves before later integration while
requiring complete source acceptance at final validation, composition and delivery.
Historical v2 records retain their original checks and evidence; new admissions
do not reuse that schema. See the [worker wave contract](references/worker-waves.md).

Dispatch observations expose the next bounded coordinator action and specific
reasons for unused worker slots. The coordinator reconciles results, refills
eligible work across slices and advances planning before waiting. CPU load,
memory, native capacity and shared claims remain admission gates; the projection
does not authorize launches or declare a program complete.
Dispatch status uses the current run's fresh native-capacity observation while
retaining other active runs' recorded constraints. Allocation remains subject to
reservation-owner checks.

Resource-only waits for an empty wave return promptly when CPU, memory or fresh
native capacity denies a new allocation. This empty result does not certify the
execution basis or readiness. Interrupted reservations still use their normal
reconciliation path, and every positive admission retains the full checks.
Only this mutation-free early deferral omits statistics reprojection; bounded
timing observations remain available.

Native capacity observations use their own authenticated publication lock, so
the coordinator can refresh them during a long admission. Worker start, recovery
claim, heartbeat and task-acceptance admission wait through transient lifecycle-lock contention, then recheck their
current authority and scope. Only acquisition retries; an operation body is
never replayed, cancellation remains interruptible, and no heartbeat is invented
while waiting. Admission checks and the 60-second observation limit still apply.
Prepared candidates with unsealed initial tests report `continue-initial-tdd`;
their queued tasks are not advertised as dispatchable. Runnable peers and pending
result admission retain priority while that preparation continues.

Program preservation reuses the admission receipt verified by the same completion
check. Each later observation verifies the evidence again; no persistent cache
turns historical evidence into current authority.

Content digests reuse successful serialization results within one Python process.
Each call first copies bounded exact JSON builtins and creates a fresh, complete
sorted content key; a miss hashes the same detached snapshot using the unchanged
pretty JSON bytes and final newline. Unsupported or oversized values use the
original serializer, preserving its errors. This does not cache file reads,
validation, Git state, locks or authority decisions. See the
[digest bounds](references/workflow-contract.md#content-digest-memoization).

Execution cleanup inventories only that execution's retained workers, with fresh
candidate and ownership verification. It does not reread unrelated candidate
content or certify those candidates; global cancellation and reconciliation still
verify the complete resource inventory. See [retained diagnostics](references/revision-retirement.md#private-recovery-evidence).

Successful wave completion keeps its execution lock while releasing the project
lock for the fresh retained-worker proof. It reacquires the project lock once,
rechecks the original caller and current authority, and publishes only if the
complete selected read set is unchanged. Contention preserves the existing
done-wave replay checkpoint. Execution-lock acquisition never waits while
holding the project lock; worker liveness retries acquisition only. Failed-wave
completion retains its serialized path. This does not isolate wave preparation
or every final freshness check from project-lock cost.
The liveness acquisition regression probes project-lock release after the
contended owner has unwound, holding the next retry until the independent probe
finishes; its real-process contention and exactly-once body checks remain required.

The dispatch observation includes unregistered, undelivered program slices and
their observed dependency, phase and retained-deferral waits. The coordinator
uses these hints for planning lookahead; ordinary owners still authorize every
transition. Composition validation releases the project transition lock while
checks run, so peer coordination can proceed under the existing aggregate-writer
reservation. See [observation and refill](references/software-factory.md#coordinator-observation-and-refill).

Validator finalization waits through transient peer lock contention and retains
interruption evidence under its own operation lock. An orphan producer requires
the counted, observation-bound [validation reconciliation](references/workflow-contract.md#validation-producer-reconciliation)
owner; recovery retains the failed trial and requires a fresh basis and checks.

An older captured TEST event missing its canonical basis can resume through the
classifier's counted [binding correction](../sdlc-classify-failure/references/worker-binding-correction.md).
The immutable proof derives the selected assignment/result identity, preserves
history and requires ordinary caller restoration. Test preparation still requires
the exact reviewed helper closure and all existing stopped-writer and scope checks.

A completed incoming candidate with a proven inherited test-driver defect uses
the counted [completed-candidate test revision](references/completed-test-revision.md).
It preserves delivered history and full original checks, then requires a distinct
plan, fresh current-head final validation and a new aggregate validation generation.
Its exact reviewed helper bridge can include the existing coordinator skill;
it grants no product-instruction changes or historical acceptance transfer.

An immutable TEST carry remains historical evidence after a later execution basis
changes. First ENV completion revalidates its exact original acceptance and native
admission, while retaining current coordinator, evaluator, runtime and writer
quiescence checks. It grants no renewed assignment or acceptance credit. New carry
publication still requires current authority.

Parallel preparation has a checked [initial TDD authoring lane](references/coordinator-authoring.md)
for an independent, unallocated candidate. Its typed data-only owner binds exact
file batches, actual preflight child custody and original native termination.
Fresh closed captures and separately reviewed historical authors can enter the
[material-input adoption owner](references/material-input-adoption.md), which
retains the complete publication, epoch, preservation, replan and resume sequence.
Explicit
[resource isolation reviews](references/resource-scopes.md) may narrow eligible
future migration/database claims while preserving runtime leases, acceptance and
all started history. The coordinator maintains ready work and refills demonstrated
native capacity; neither a policy ceiling nor a synthetic test proves product speed.

An optional [final-validation isolation review](references/final-validation-isolation.md)
permits proven checkout-local checks beside disjoint workers. Worker, evaluator
and runtime owners check compatibility in both admission orders. Global checks
and unknown runtime effects remain exclusive; cleanup and counted recovery retain
their original authority.

Wave preparation verifies each prior wave once per invocation and compares both
repair-ownership fields using one freshly validated record per unresolved wave.
The latest active repair-authority check remains separate. Later operations
verify again; there is no persistent proof cache or changed admission gate.

Reviewed future dependency revisions retain deferred work and fence clean,
unallocated candidates until explicit rebinding and a distinct locked plan.
Only exact, quiescent cohorts qualify; registered rows and acceptance stay fixed.
See the [software factory](references/software-factory.md) for the owner sequence.

Completed, unfinalized candidates can reconcile evidence-only canonical prose
through a [journaled cohort update](references/factory-evidence.md). Requirements,
acceptance, original task/wave proofs and repair budgets remain unchanged. The
paired publisher still owns document writes; fresh semantic settlement, execution
bases, candidate validation and delivery gates remain mandatory.

Material steering and cancellation also preserve verified deferred candidates.
Wave retirement and run resumption recheck the immutable deferral owner before
excluding historical work; they retain its task membership, basis, issues and
physical resources. Live writers, damaged proof and stale non-deferred candidates
still block continuation. New independent work binds the new accepted epoch.

Candidate admission happens before freezing a new preparation base. The private
`retire-unadmitted-preparation` owner archives an exact stranded base only after
proving that it has no execution history or resources; normal preparation keeps
its strict source checks. See the [workflow contract](references/workflow-contract.md).

In-place workflow updates use the installed bytes at a safe operation boundary
and normal reviewed basis settlement. No runtime version store or project restart
is required. The classifier's typed continuation can retain checks proven
unaffected by the exact helper change; see
[software factory](references/software-factory.md#in-place-skill-updates).
Phase states accept bounded canonical skill names and output-checkpoint tokens.
That syntax does not grant workflow authority or complete a repair.

The [concurrent SDLC factory](references/software-factory.md) separates agent
judgment from deterministic workflow authority. A headquarters session steers
accepted intent, one native coordinator schedules each run, and fresh workers
implement and test their exact assignments. Independent slice candidates may
run concurrently; one aggregate owner composes and validates their exact heads.
Each existing execution retains its immutable impact receipt across a peer's
semantically identical settlement. The owner verifies current objective and spec
authority, authenticates receipt ancestry, and still rejects semantic or basis
drift; a peer's checkout-specific publication proof cannot replace that receipt.
Physical candidate capacity is separate from current task writer claims. The
claim owner conservatively includes active tasks and shared reservations, retains
claims across interrupted allocation/release, and rechecks worker entry. Future
shared documentation remains planned without blocking an otherwise independent
writer; active singleton and shared-file claims still serialize.
Completed-task admission follows the canonical selected assignment and its
validated helper-revision history. The original task assignment remains
provenance; changed or missing admission evidence still denies claim release.
An explicit quiescent phase upgrade preserves old checkpoints and pending
verification before switching to execution-scoped state. It does not activate
new workers, change policy or transfer an old test result to a new candidate.
The run-wide SDLC default is eight workers, with memory and native-slot admission.
Omitting preparation's optional capacity uses the selected run policy; it does
not introduce another default or override an existing policy. Explicit invalid
or conflicting values are rejected by the policy owner before allocation.
Implement keeps its separate default. Upgrades and shared-input changes require
explicit quiescent transitions; historical evidence never becomes a fresh pass.

HQ owns shared skill/helper repairs and the bounded post-install watch. It uses
`troubleshoot`, fixes canonical source and installs reviewed payloads at affected
consumer quiescence. The coordinator retains run evidence, issue accounting and
live transitions. Installed file parity is followed by actual owner observations;
ordinary worker tests need no HQ approval. See the
[maintenance handoff](references/software-factory.md#shared-workflow-maintenance).

Post-source-seal steering failures use a read-only quiescent diagnostic proof.
It binds current sealed inputs and retained workers while keeping the old plan
and basis historical. Reviewed helper drift grants no adoption or worker effects;
fresh planning remains the execution owner. See the [source revision contract](references/source-revision.md).

The private [source-input revision owner](references/source-revision.md) seals
reviewed contract and manifest corrections with one journaled objective revision.
It preserves failed workers and original inputs, then requires fresh planning and
acceptance. Inherited environment obligations bind an actual replacement before
claim and require its producer-owned acceptance and normal finish/admission.
Sealed continuation retains additional design gates through the original repair
chain; it never declares an old task complete or renews repair allowances.
Source receipts retain every obligation hash in a typed projection after full
validation, binding omitted manifest collections by digest and count. This avoids
duplicated source content while preserving the four MiB private record limit.

Private design-draft lint failures during an unchanged pending source revision
use typed observation and counted repair. Reviewed helper updates append immutable
adoption receipts without rewriting the prepare or basis. Restore the original
specification repair before source publication or sealing; observation grants no
effect authority. Failed drafts and ordinary per-issue allowances remain intact.

An already-authored source revision has a separate counted amendment route for
a maintained-provenance dependency. It preserves preparation, publication and the
obsolete candidate, relocates only the new manifest, and derives only declared
active digests. Normal sealing requires the original validator's fresh success;
helper adoption alone changes no product bytes or repair allowance.

Exact helper reviews also cover replacement of the existing selected-catalog
`sdlc-implement-plan/SKILL.md` workflow instruction when a recovery capability
requires aligned worker guidance. The old and new hashes remain explicit in the
review and immutable bases. Instructions outside that helper closure, product
`AGENTS.md`, task claims, acceptance and specification changes remain excluded.

Counted support-helper repairs recover the sole remaining blocked task through
the [helper-only recovery owner](references/workflow-contract.md#helper-only-recovery-of-a-blocked-task).
The reviewed extension permits finished, ordinarily admitted peers only with
exact immutable assignment, result, acceptance and termination proofs. It keeps
old assignments and failures, admits only reviewed helpers with unchanged product
and acceptance inputs, and requires fresh recovery and validation. Other active
or reserved tasks and ready peers in the wave remain a blocker. Integration of
admitted peers requires their explicit proof through every helper-only basis
revision; peer history is never rewritten. Eight real-Git cases and existing
helper/classifier regressions pass. Scoped Codex installation and native recovery
now pass through typed test intake, separate test repair, original acceptance,
ordinary restoration, peer integration, combined validation and cleanup. Failed
observations and downstream gates remain retained; full product delivery and
measured throughput are separate claims.
An introduced helper regression can receive the classifier's `failed_verification`
outcome only with exact stopped-worker and unchanged-candidate proof before
original-oracle replay. It retains the spent attempt and all unresolved obligations;
fresh diagnosis and counted recovery remain required.
Stopped diagnostic intake may observe a helper-only delta against that exact
completion while retaining the old basis. It grants no worker authority; the next
helper revision still requires full review and fresh recovery.
Typed suspended-issue recurrence can also consume an exact reviewed stopped-task
proof. This read-only check retains the old selected basis, binds current native
termination and candidate state, and rechecks any helper-only update against its
passing review. It grants no assignment, recovery or worker authority. The
classifier owns causal identity, lifetime counts and ordinary parent restoration.
Typed reviewed-worker intake uses the same pure stopped proof for a distinct
validation issue. Candidate-test intake instead requires current helpers and exact
in-claim changed test source. Its [eligibility and recovery checks](references/workflow-contract.md#candidate-test-recovery)
protect frozen acceptance and declared inputs, then revalidate before a fresh
worker claims the counted repair. Later monitoring allows authorized test edits.
Acceptance commands keep their frozen repository-root working directory, including
nested projects; container checks retain their declared project scope.

Sensitive-text screening recognizes the exact standard OAuth field name only in
unquoted, colon-labeled field-list prose. Literal assignments and every later
match remain screened; no source, generated-file or fixture exemption exists.

The [shared continuation policy](../sdlc-start/references/continuation-policy.md)
allows ten repair attempts per distinct issue within a feature across repair
owners and fresh sessions. Exhausted issues retain their evidence in the private
Unresolved-queue while eligible independent work continues. Deferred candidates
remain frozen and consume physical worktree capacity; unresolved required work
cannot be reported complete. A current blocked result and exact observed native
termination can prove that an allocated worker has stopped. Deferral preserves
its assignment, task, wave, acceptance and repair history, then releases only its
worker and scheduling slots. Independent validation, allocation and worker arming require that
immutable proof and completed capacity reconciliation; a deferred status alone
is insufficient. Arming counts dispatched peers from the same verified current
inventory; retained deferred rows do not consume native slots, while armed peers
that have not started still do. Existing runs adopt the policy without resetting history.

[Deferred recovery](references/unresolved-recovery.md) has explicit coordinator
admission for diagnosis while authored candidates stay frozen. Chained episodes
bind an owner-returned helper delta over the historical basis for review, even
when current planning has advanced. Diagnosis preserves the old epoch and
candidate. Counted admission still requires the current execution basis,
predecessor and delivery checks before an intent or attempt is recorded. They
retain original failures and budgets; only a proven cause and counted dispatch
restore ordinary recovery. Original verification and causal completion resolve
the issue separately from slice delivery. Bounded checkpoints contain protected
evidence references, and secret-screen audits expose rule/location metadata
without retaining matched values or expanded commands.

Interrupted re-deferral keeps ordinary consumers blocked while its exact pending
operation completes shared integration accounting. Replay verifies the preserved
candidate, stopped writers and history without renewing the repair allowance.

The shared owner supports [fresh SDLC coordinator handoffs](references/session-renewal.md)
when the user explicitly authorizes renewal. A complete clean checkpoint freezes
continuation facts, releases the predecessor and admits one observed native
successor. Launch ambiguity stays pending; no objective, budget or worktree is
reset. Ordinary public Worktree actions and Implement behavior are unchanged.
Handoff regression checks also exercise standalone CLI processes so sibling
loading does not depend on prior intake imports in the same interpreter.

Between executions, the bound coordinator can seal an already authorized,
reviewed support-source repair through the private Worktree owner. The
[support repair contract](references/workflow-contract.md#support-source-repair-commits)
binds accepted authority, installed local provenance, exact source bytes and
review evidence. It preserves product state and root-commit receipt rules.

Document-driven SDLC uses [reviewed phase planning](references/phase-planning.md)
to preserve supplied milestones or derive missing ones. Program admission and
revalidation compare exact phase definitions with the accepted source manifest;
bounded delivery slices and task execution retain their existing owners.

`worktree` creates full-repository linked worktrees for parallel monorepo work
and integrates each committed child locally into the current non-default source
branch. Child branches are never pushed or used for pull requests.

Both coordinators use the shared stop-before-repair worker boundary. An
unexpected failed check or blocking review finding returns preserved evidence
and a blocked result before any repair or rerun. Only negative outcomes declared
in immutable assignment validation before execution are expected feedback.
Required safe teardown and lease release remain allowed. The owning coordinator
classifies and authorizes recovery or replanning; workers cannot relabel failures
or erase them with a later successful check.

Read-only discovery has a different purpose: an absent path or empty search is
informational only when the assignment does not require its presence. Preserve
the diagnostic and continue bounded discovery in the same authorized scope.
A read-only observer's rejected arguments may be corrected from its actual schema
only when no product, validation, runtime or workflow operation executed. Missing
required artifacts, authority denials, uncertain effects and failed validation
checks still require the blocked handoff. An enclosing shell's exit code does
not establish a required component's outcome; unavailable evidence stays unknown.

Typed design/test/validation revision releases exact terminated worker slots. After the
revision is sealed and replanned, the shared owner archives failed candidate
bytes and Git history before retiring their owned checkouts and releasing
physical capacity. [Archive verification and interrupted retirement](references/revision-retirement.md)
keep recovery evidence separate from admitted product work and acceptance.
Sensitive or oversized candidates may remain under verified protected retention:
streaming fingerprints preserve their exact identity, all files stay in place,
and their capacity remains charged. Independent work can continue at available
capacity; retained diagnostics never count as cleanup or accepted implementation.
Historical retained-wave checks require released runtime leases for their exact
assignments, so a later wave or slice can verify its own active lease. Current
admission, retirement and completion keep their broader quiescence checks.
Helper recovery authenticates the selected old basis through the immutable
blocked receipt and assignment before adopting any reviewed helper change.

SDLC container acceptance keeps exact process and container cleanup under the
shared owner. Physical-host memory monitoring belongs to the caller or its
declared active outer monitor; sandboxed workers do not repeat unavailable host
probes. The [task acceptance contract](references/task-acceptance.md) requires
fresh visibility, continuous monitoring and exact cancellation on critical or
unknown observations. A prelaunch failure remains distinct from a failed test.
The documented acceptance example is loaded through the canonical policy reader
in regression checks; criterion `purpose` is separate from command-definition fields.
Exported source directories and inventory remain readable by the nonroot
container while their enclosing host temporary directory stays private.

Command acceptance retains bounded, non-authoritative JSON-line diagnostics after
process-group quiescence: line ordinals, integer exit codes and fixed outcome
enums only. Raw output and arbitrary stage names or result values are not saved.
Invalid or oversized diagnostics report unavailable; command outcomes and full
stream hashes/counts remain independent. See the [workflow contract](references/workflow-contract.md)
for limits and the distinction between observations and acceptance evidence.

Task-acceptance admission and acceptance evidence publication wait for a
contended lifecycle lock within the original invocation. Admission rechecks the
current worker and assignment after acquisition. Checks run once; publication
rechecks the candidate, and interruption cleanup uses the same acquisition owner
to retain failed evidence. Body errors propagate without replay; capacity and
admission limits stay unchanged.

Before actions with known access prerequisites, both worker envelopes direct
agents to supported tools and native approval mechanisms. An approval request
does not grant access, a denial remains a policy/authority stop, and a failed
validation check or runtime operation still requires the blocked handoff. Recovery uses
the existing shared engine with a stopped predecessor, released runtime,
unchanged assignment and fresh identity; it never grants permission itself.

## Shared workflow reporting

Shared worker observations bind the assignment, native session, attempt and
heartbeat sequence to monotonic clock provenance. UTC is display information;
clock loss or restart leaves incomparable ages unknown without terminating work.
New task records use `workflow/execution-task-v4`; old records are preserved and
rejected before effects.

SDLC milestone notifications carry a concise, timestamped
HQ/coordinator/wave/task/worker-claim diagram. Semantic presentation IDs suppress
heartbeat-only repeats; recorded delivery, reserved slots and native liveness
remain separate. Completed history is collapsed with explicit omission counts
and a compact ASCII tree for terminal clients. The Mermaid projection uses plain
rectangles, wrapped labels and the terminal's bounded subset.
Execution milestones include TDD sealing and pending revisions; a milestone
alone never adds a worker or a recorded delivery. Task-derived purpose excerpts
and wave batch sizes explain the work. Hidden history, deferred details and
size-limit omissions have separate counts; hidden links are not work items.
Shown plus hidden records reconcile within unfinished slices, independently of
the full-program delivery counter. See the
[reporting contract](references/statistics.md).

Implement and SDLC use the same observational statistics journal, architecture
inventory and read-only projector. Initial reports precede specification bootstrap;
current and immutable terminal reports retain measured facts and explicit gaps.
Observed running workers remain separate from reserved slots. Delivery and cleanup
require their own owner receipts. See the [reporting contract](references/statistics.md).
Repair statistics retain factual dispatch totals under the adopted per-issue
policy without requiring or inventing a feature-wide ceiling.

## Public Actions

```text
$worktree [add] [<task>] [--project <directory>] [--reuse <exact-name>]
$worktree integrate <exact-name> [--restart]
$worktree remove <exact-name>
```

Manual creation requires the complete primary checkout to be clean.
Implement/SDLC automatic outers use [scoped admission](references/automatic-projects.md#scoped-automatic-admission):
every supported start allocates committed input without importing human dirt.
[Delivery](references/automatic-projects.md#delivery-target-handoff) selects the
current non-default branch or an owned fresh-default checkout. Final promotion
requires the selected destination to be clean.
Input declarations use validated string claim kinds and canonical paths;
malformed declarations fail through the input owner before workflow mutation.
Creation captures the
exact current local feature-branch SHA and uses:

```text
git worktree add --no-track -b <generated-child> <path> <captured-source-sha>
```

The helper completes a nonmutating preflight before it creates or locks private
state, then repeats the same checks under the lifecycle lock. The sibling
worktree parent and `.worktree-skill` directory must be canonical directories,
never symlinks. Concurrent first-use directory creation accepts another
creator's canonical directory, then revalidates it before acquiring the
lifecycle lock. Files and symlinks remain errors; selection and activation
still run under the same lifecycle lock.

Commit preparation and Worktree ownership transitions share the selected
agent's repository lock under its private configuration home. Claude uses
`CLAUDE_CONFIG_DIR` (default `~/.claude`); Codex uses `CODEX_HOME` (default
`~/.codex`). Standalone script installation includes the shared runtime;
install the full catalog for workflows that call sibling skills.

Codex and Claude are used independently. This lock coordinates callers within
one selected installation; it does not provide cross-agent synchronization or
workflow handoff.

Sensitive-content screening recognizes unquoted dynamic calls and lookups with
one trailing argument comma or statement semicolon. Credential-like literals,
malformed or multi-value expressions, and neighboring sensitive assignments
remain subject to the same screening before commit admission.

Implement uses the shared private `prepare-specs` transition to allocate its
integration checkout before initial specification publication. The following
`prepare` journals and commits only the published canonical pair, then freezes
execution and creates worker waves. This preserves the accepted source and
keeps initial spec changes out of uncommitted worker inputs. These are internal
workflow transitions, not additional public Worktree actions.
SDLC's `prepare` owns the initial source contract commit after objective impact
and plan validation. It admits only the published canonical pair and exact
validated document inputs, rejects unrelated changes, and journals the parent,
branch, objective, plan, file hashes and tree before committing. Recovery accepts
only the matching clean direct child. Managed SDLC intake acquires ownership
before authoring; preparation records the contract head in that lease before
creating integration. Clean sources must match accepted or completed workflow
checkpoints; arbitrary commits cannot substitute for this transaction.

The transition helper consistently selects the private execution with
`--execution`, including worker reconciliation. Ordinary feature executions
and document delivery slices use the same argument; it does not change task
feature membership or coordinator authorization.
For a proven active-task design defect, private `prepare-design-revision` consumes
the canonical classifier's active counted dispatch, exact native terminations
and released leases. It retains the unmerged failed wave before the semantic
owner publishes a corrected pair. Private `seal-design-revision` seals only that
owner-validated pair, journals the exact parent/tree, and safely resumes an
interrupted commit. Fresh impact and replanning then create new assignments;
old failures and worker artifacts remain historical evidence. See the
[execution-plane recovery sequence](../sdlc-prepare-execution/references/execution-plane.md).
The same typed revision owner supports classified active-task test defects via
private `prepare-test-revision` and `seal-test-revision`. It freezes exact
existing test files, requires a byte-bound semantic review, protects canonical
specs and independent harnesses, and preserves the original TDD seal. Corrective
planning creates new assignments and reruns invalidated gates; neither review
nor fixture sealing proves product acceptance.
Task IDs remain stable when ordinary future replanning removes an unallocated
consumer. Canonical positive `TASK-NNN` numbers must increase, but may contain
gaps. Fresh plans start at `TASK-001` with contiguous numbering; corrections use
new IDs above the prior maximum. The replan owner still preserves started task
definitions and retained acceptance policies and proves removed future waves
resource-free. Replace a consumer that needs a new producer with a genuine new
task and criterion; never renumber history or insert a dummy task to fill a gap.
Prospective [admitted candidate preservation](references/candidate-preservation.md)
can retain an admitted peer's exact committed bytes across a TEST revision as
input to a fresh task. It requires original acceptance to run afresh, complete
task-contract equality, immutable donor provenance and an exact prestart abort
transaction; it does not carry acceptance or weaken full-wave admission.

After a sealed test revision, the ordinary distinct-plan replan creates the next
basis with the reviewed current helper closure. Old assignments, seals and repair
obligations remain unchanged; plan admission does not prove product acceptance.
Revision preparation keeps shared effects globally quiescent. Retained deferred
membership is historical only when the frozen deferral and completed capacity
release still verify. A test-only revision without helper adoption may proceed
beside independent peer work when the canonical inventory proves disjoint frozen
claims, registered checkout and branch identities, current authority and bound
runtime ownership. Missing or ambiguous proof denies before effects. Preparation,
authoring, sealing and replay use the same isolation boundary; partial target
retirement retains claims until exact whole-wave retirement is established.
After sealing and fresh-basis replanning, test-revision candidate archival also
permits positively isolated assigned or running peers, including when the sealed
revision contained helper adoption. No helper change occurs during archival.
Existing verified archive records authenticate an absent target during replay;
its logical path and ref remain protected against overlap. Unknown ownership and
non-test revisions still require global quiescence.
For a necessary helper fix, `prepare-test-revision --helper-review PATH` accepts
the same exact `workflow/support-helper-review-v1` under private `context/` as
mechanical baseline revision. Bind the immutable counted TEST event's blocked
worker result, exact selected assignment and candidate bytes, unchanged non-helper
basis inputs, and passing code/security/check evidence for the complete helper
delta. The target wave may also contain admitted siblings, but their exact
result commits, non-null task acceptance, admission and termination must verify.
Every affected global allocation must be independently stopped with released
runtime leases; missing members, unstarted reservations or unknown execution deny.
Selected assignments may use authenticated helper or baseline revision lineage;
never rewrite their original assignments or bases. Freeze this complete proof
through preparation, exact partial-retirement replay and sealing. Only the
owner's journaled commit and completed seal may explain their corresponding HEAD
and coordinator transitions. Ordinary corrective replanning selects the future
basis. Retained admission is historical evidence and grants no acceptance carry,
fresh worker or completed repair; all pending parents and invalidated gates remain
required. Mechanical validation and source revision retain their exclusive rules.
After a sealed candidate design revision, private `settle-objective --execution
EXECUTION` settles the explicitly registered candidate's canonical pair. Omitting
the selector retains aggregate scope. Unknown or foreign candidate selectors deny;
they never fall back to the aggregate. Replanning, wave admission and other
execution-bound impact readers carry the same explicit execution identity.
Interrupted authoring checkpoints verify the exact journaled clean direct-child
commit before reading the saved basis across the pending HEAD update. Ordinary
basis verification stays strict; unjournaled or altered commits remain rejected.
When a sealed test revision replaces an assignment with pending repairs, the
private [test verification continuation owner](references/test-verification-continuation.md)
binds original environment checks to an actually accepted, finished and admitted
replacement. Caller-only ancestry carries the full invalidation union while
requiring separate original-operation verification. An explicit completed-helper
review can bind the unchanged accepted assignment to normal helper-only settlement
at a drained integrated boundary; no phase migration or acceptance replay is needed.
It preserves the full gate union and repair history without completing the old
task or granting execution authority.
Mechanical Python formatting defects in the admitted baseline use private
`prepare-validation-revision` and `seal-validation-revision`, retaining their
`VALIDATION_DEFECT` classification. Exact formatter output, configuration,
AST/comment preservation and reviewed behavior constrain the mutation. An explicit
local-import-order correction additionally requires exact test-function scope,
unchanged import contents and a bound review of import-order effects; every other
AST node and comment attachment remains protected. A reviewed
helper-only closure can enter revision without a replacement worker; old
assignments and basis stay immutable until ordinary corrective replanning.
See the [mechanical baseline revision contract](references/validation-revision.md).
Its distinct same-task transaction preserves allocated task and criterion IDs
when every affected candidate is stopped, uncommitted and unadmitted, with a clean
index. It advances only reviewed baseline files outside candidate claims and dirty
paths, preserves candidate edits, and appends assignment and handoff lineage.
Each task still needs individual classified recovery and original acceptance.
Integrated plan-command repair uses diagnosed, counted authority and an
immutable equivalence review. Corrective tasks run before untouched future
work; a no-change proposal still requires independent acceptance. Failed
receipts and every reviewed plan remain linked through successful resolution.
Terminal cancellation retains unresolved integration without rewriting it.
The shared plan parser preserves multiline task contracts and ownership lists,
and rejects empty fields, duplicate fields and malformed task headings before
preparation. Implement and SDLC consume this same parser.

Communication stays within current run/assignment ownership, with
HQ-only exceptions for specific shared-file conflicts; native delivery is not a
membership or authority check. See the software-factory communication contract.

Receiptless coordinator-caller repairs remain separate original-operation
obligations; replacement proof preserves their ancestry without inventing worker
receipts. Explicit reviewed helper follow-ups can support a later normal basis
settlement while retaining the original phase upgrade and finished assignment.

`--project` selects the returned starting directory; it is not a sparse
checkout, branch argument, staging boundary, or changed-path restriction.

Both coordinators use the shared [execution health](references/execution-health.md)
contract: delayed startup and progress thresholds trigger observation without
expiring healthy work. New policy requires fresh assignments after prior writers
are quiescent. Prepare handoffs before arming and spawn immediately afterward.
Validation and final delivery evaluators retain durable ownership while checks
run outside coordinator locks. Incomplete output or unproven cleanup blocks
receipt publication, retries and successor admission until reconciliation.
Temporary lifecycle-lock contention remains an unknown health observation and
does not terminate a running evaluator; actual authority loss still does. A
qualified observer repair uses ordinary same-plan helper settlement for a fresh
evaluation while retaining the interrupted operation unchanged.
Both verification runners bind result callbacks to the collected test identities,
preserving case accounting when fixture setup changes test-object attributes.
Factory source regression tests freeze Git commit dates and verify separate
checkout paths and branch refs, parent bindings, and identical reviewed trees.
Matching aggregate and integration commit hashes are valid when Git object
content and metadata match; hash inequality is not an ownership boundary.
Failure observations retain bounded exception types and catalog-relative source
locations. Messages, source text, local values and external paths are excluded.

When `<task>` is omitted, `add` normalizes the resolved project directory's
basename into the task slug. For example, invoking `$worktree` from `skills/`
creates `project-skills-<6-hex>` on branch `feature/skills-<6-hex>` under the
sibling worktree parent and returns `<worktree>/skills` as the starting
directory. An explicit task keeps using its derived public-safe slug; a
basename that normalizes to empty falls back to `work`.

After `add` or exact `--reuse`, Codex verifies the child from that returned
directory and uses it as the working directory for subsequent development
commands. This is command routing, not a promise that a subprocess changed the
parent shell, Codex workspace, or editor window. Opening or retargeting an
editor remains an explicit user action; integration and removal still run from
the primary checkout.

## Parallel Development, Serial Integration

After creation, the source branch and its children may advance independently
until integration starts. Later source commits do not appear automatically in
existing children, and exact `--reuse` never rebases or refreshes a child.

```text
<source-branch> advances independently
           +
child A / child B / child C advance independently
           |
           v
integrate each child serially into <source-branch>
           |
           v
publish the accumulated <source-branch> once
```

Run `$worktree integrate <exact-name>` from the primary checkout. A fresh
integration follows one canonical order:

```text
primary checkout on <source-branch>
           |
           v
read-only child and source preflight
           |
           v
safely commit eligible ordinary child dirt
           |
           v
safely commit eligible source dirt
           |
           v
revalidate exact clean source and child heads
           |
           v
create and validate the private candidate
           |
           v
fast-forward <source-branch> to that candidate
```

Use these boundaries:

- `add` still requires a clean primary checkout. A fresh `integrate` may create
  one whole-repository local child commit and then one source commit when the
  complete diffs are coherent and safe, no Git operation or conflict exists,
  and no integration reservation or orphan candidate exists.
- Automatic integration commits apply only to ordinary children. Implement and
  Agentic SDLC execute committed history through shared private workflow
  transactions. Active coordinator leases keep nested dirt with its owner.
- Each automatic commit uses repo-root `git add -A`, a truthful message, and
  normal hooks. The reviewed staged tree is bound to the resulting commit tree;
  hook-added content requires complete actual-commit review before integration.
  A durable source-scoped preparation claim blocks competing integration,
  nested lease acquisition, removal, and publication while ordered commits are
  created. A successful commit is retained if a later step fails; retry uses
  the same preparation evidence instead of resetting or duplicating it.
- Worktree ownership transitions and the direct `$commit` transaction share
  one Codex-private lock derived from the Git common directory. An active
  Worktree preparation or reservation for the source ref blocks direct commit;
  neither workflow adopts or rewrites the other's claim.
- The final preflight freezes exact clean source and child SHAs. Candidate
  creation compares those SHAs and the private preparation token again while
  atomically consuming the claim into its durable reservation.
- If an interrupted handoff leaves both the exact preparation and its
  reservation, a token-bound retry validates both records and consumes the
  preparation before candidate work resumes.
- Integrate one child at a time. The next child therefore starts from all
  source commits and previously integrated children.
- Once an integration attempt starts, keep both source and child heads stable.
  Neither checkout is auto-committed during resume, validation, conflict
  recovery, or restart. Source movement makes the retained attempt stale and
  requires an explicit reviewed `--restart`; child movement also fails closed.
- Explicitly aborting only a preparation claim preserves all Git commits and
  requires a fresh preflight. Orphan candidate branches, paths, symlinks, and
  registered worktrees always block instead of being adopted.
- Resolve merge conflicts only in the returned recovery candidate, then repeat
  the same integration command. Never resolve them in the primary or child
  checkout.
- After all children are integrated, publish only the accumulated source
  branch. Remove each child separately after its exact local integration proof
  is recorded.

Owned SDLC verification profiles propagate through coordinator Git, linked
workers, native dispatch and qualification subprocesses. The shared validator
rechecks exact repository membership and fixed configuration before Git use;
existing task leases, registration and promotion gates remain authoritative.
Ordinary worktrees without a verifier profile keep their existing behavior.

## VS Code Worktree Discovery

VS Code users can enable automatic Git worktree discovery in their user or
workspace settings:

```json
{
  "git.detectWorktrees": true
}
```

VS Code then lists detected worktrees in the Source Control Repositories view,
where each worktree can be opened in the current or a new window. This optional
editor setting is separate from the skill: `worktree` does not change VS Code
settings or open an editor. See [Git branches and worktrees in VS Code][1].

[1]: https://code.visualstudio.com/docs/sourcecontrol/branches-worktrees

After the guarded commit phase, integration creates a durable private merge
candidate from the exact preflight source head, merges the exact child head with
`--no-ff`, retains conflicts for developer resolution, and exposes the exact
candidate for non-mutating alignment/tests. Only that validated SHA may
fast-forward the clean checked-out source branch. Cleanup remains a separate
proof-gated action.

Agentic SDLC may use private nested worktrees inside one child. Its lease blocks
outer integration until internal promotion, cleanup, alignment, and evidence
gates finish. Managed Agentic SDLC remains pending
until exact source-integration proof is recorded. At that boundary the caller
returns the recorded primary path plus the exact
`$worktree integrate <generated-name>` command and stops; only a fresh explicit
user invocation from that primary checkout may start outer integration. A
workflow continuation or recorded next skill must not invoke it automatically.
Run completion requires that separately recorded merge identity and freshly
validates the authoritative integration proof before publishing completion
evidence, terminal state or bindings. It cannot record missing proof. Implement
retains its released-lease completion behavior; unmanaged completion is unchanged.
Lease reconciliation may update metadata, and proof describes the observation
time rather than fencing later external Git changes.
Ownership-manifest schema v5
records whether a nested lease is `active` or `released` plus its exact owner
and token, so a missing lease record cannot silently unlock the outer lifecycle.
Lease schema v5 retains ordered promotion heads and persists an exact
`released` terminal receipt; replay is accepted only when owner, token,
promoted head, clean outer checkout, and absent resources still agree.
Integration and removal rebind the receipt to the exact manifest and live outer
identity and rescan all private resources, so receipt tampering or resurrection
cannot cross the outer lifecycle boundary.

TDD and final seals use Git whitespace cleanup explicitly and compare the full
committed message with native Git normalization of the recorded intent. Creation,
interrupted recovery and historical verification preserve bodies, indentation,
Unicode and comment lines. Hooks stay enabled; substantive message rewriting
blocks seal publication and retains the commit and intent. Recovery never amends,
resets or creates a duplicate seal, and retains parent, cleanliness and scope
checks. Other task-finish message handling is unchanged.
Removal keeps an exact private removal-intent snapshot until receipt, manifest,
and resource revalidation finish; interruption at either deletion boundary is
therefore retryable without losing the receipt compare-and-set anchor.

Implement and Agentic SDLC use the shared workflow execution substrate documented
in [workflow-contract.md](references/workflow-contract.md). Worker launch envelopes,
strict native-result ingestion and immutable per-attempt receipts share this
owner across parallel and sequential adapters. Blocked or replan results stop
new dispatch while active peers drain; recovery preserves historical receipts.
Launch prompts contain only the assigned task's executable checks and their
Git-root working directory, read from its immutable basis and validated plan.
Missing, changed or unsafe evidence blocks launch; a newer coordinator plan
cannot replace historical task context. Independent acceptance still runs
through its owner after worker termination.
Accepted objectives,
immutable bases, fresh task worktrees, slot refill, result admission and delivery
share these Git lifecycle primitives. Execution bases also bind mandatory workflow
references, supporting owner instructions, and the worker result schema, so
contract drift is rejected before task dispatch. Obsolete persistent-lane state is rejected
and retained without conversion or cleanup.
Automatic aggregation checks frozen execution and validation fingerprints using
the producer's canonical digest; current and historical reads both reject
changed evidence. See the [automatic project contract](references/automatic-projects.md).
Cancellation retains unfinished work and leases. After the Worktree owner removes
an interrupted, unleased outer, cancellation reconciliation verifies exact
resource and ownership-record absence before releasing the project claim and
admission slot. Historical outer metadata alone cannot keep that slot occupied.

Native worker output uses a provider-supported schema. Local result validation
enforces status-dependent spec gaps and unique typed requirement/design IDs.
Launch failures retain the native exit code and a fixed schema-rejection label
when recognized; raw native error output is never reflected in the result.
Rejected structured results retain a fixed reason identifying the failed guard,
including status/spec-gap mismatches. Diagnostics never echo rejected values or
unknown field names, and invalid results remain `WORKER_FAILED`.

Native `task-arm` and `authorize-recovery` validate the selected home, registered
project/run, canonical assignment and current coordinator binding before
admission. The shared launch envelope declares the project-state directory and,
for runtime tasks or recovery, the shared runtime-lease directory. Native adapters
verify effective coverage, including inherited grants, without changing sandbox
mode or approval policy. Explicit command cwd control satisfies the owner checks;
a separate spawn cwd setter is unnecessary. Check these capabilities before
arming. The sequential adapter adds the directories and completes admission
before spawning. Unavailable host
capability blocks launch. The owner prepares missing lease storage after checks.
These grants include sibling project runs and shared lease records; helper
ownership and write-claim checks enforce finer authority, not OS isolation
between records. No grant permits unrelated state edits.

A zero-exit worker still awaiting `task-start` may return a screened blocked or
replan diagnostic as `prestart_result`. Input and canonical result are each
limited to 64 KiB. This remains `WORKER_FAILED`, stops later assignments and
grants no result receipt, completion, recovery or replanning authority. Invalid,
oversized or implemented output yields only a fixed reason; terminal liveness
failures retain precedence.

Workers can return `blocked` with empty spec gaps when a non-specification failure
leaves work or validation incomplete. After full validation, the dispatcher
returns `WORKER_BLOCKED` with the validated `worker_result` and exit 2, stopping
later assignments. The coordinator owns diagnosis after observed termination;
blocked evidence never enters task completion, admission or integration. Workers
must report unperformed checks honestly instead of inventing a specification gap.

SDLC blocked-worker recovery now enforces the classified, counted repair at both
authorization and ownership transfer. Its v2 authorization binds the exact
blocked receipt, dispatch, integration commit and current fingerprints. Direct
recovery requires an active counted repair. Separately reviewed
[helper-peer coverage](references/stopped-helper-cohorts.md) can bind a succeeded
source repair to an exact independently classified peer; completed repairs are
never reusable merely because the blocker key matches. Runtime consumers can
observe the typed authority after transfer through the read-only recovery owner,
which rechecks its provenance, the exact fresh worker and prior
termination without changing the phase, task or lease. Ordinary Implement
and interrupted workers without results retain their existing recovery contracts;
see the [shared contract](references/workflow-contract.md) for evidence fields
and permitted routes. Worker prompts also require discovering existing project
instruction files before reading them; absent optional instructions are not
required artifacts.

Push and PR guards classify the primary and every linked checkout against Git
metadata, ownership manifests, integration reservations, and nested lease
resources.
Private candidates/workers, partial or malformed ownership, and resurrected
absent resources fail closed; only the primary source and genuinely unmanaged
manual worktrees may publish.

Private state lives beneath the sibling worktree parent. Old state schemas are
rejected without migration. The helper never fetches to choose a base, pushes,
creates PRs, deletes remote refs, force-removes worktrees, rebases, or
cherry-picks.

The shared [worker wave contract](references/worker-waves.md)
freezes worker/wave/physical-worktree limits, admits independently verified
no-change results, and requires producer-owned combined-wave validation receipts.

SDLC readiness, pre-effect correction and diagnostic helpers use the existing
coordinator and shared capacity owner. Result launch contracts include a read-only
`check-result` argv and canonical schema. Workers create private result and evidence
files with a restrictive creation mask, new directories at `0700` and regular files
at `0600`. Before the first check, they verify exact result ownership, a single
hard link, no symlink and the 4 MiB bound; permission preparation never authorizes
retrying a rejected check or changing its outcome. Status includes bounded inclusive stage
timing and idle reasons; these do not establish native overlap or a speedup.

Shared [invariants](references/workflow-invariants.md) keep ownership and evidence
rules available to every SDLC phase; detailed execution and delivery contracts
load when their operations require them. Statistics index loaded history and
reuse each source within one observation, then recheck coherence. No authority
cache crosses transitions, Git effects or input archival.

Readiness accepts up to 256 distinct input files and visits at most 4096 entries
before failing without truncation. Directories consume only the traversal bound;
unrelated entries in the plan directory also count toward that bound. Symlinks
and special selected inputs are rejected. The classifier captures exact current
blocked-worker bindings before repair, including checkpoint identity and every
fingerprint key; stale recapture cannot rebind an existing receipt.

`evals/benchmark_workflow_overhead.py` compares complete frozen catalogs with
seven randomized pairs, untimed fixture setup/warmup and output-equivalence
checks. Keep its generated JSON outside the skill. Its local helper measurements
do not establish native activation or total implementation speed.

Execution Git commands, including commit hooks and byte-exact seal-message
plumbing, use the shared bounded process owner without a duration deadline.
Ordinary hook descendants must be quiescent before returning or initiating Git
recovery. Tool counters include these observed execution commands.
Content screening streams complete Git diffs through the same sensitive-text
matcher without retaining the aggregate diff. Each UTF-8 line remains bounded
to 4 MiB; malformed or oversized lines fail closed. Successful exit, complete
streams and proven process quiescence are still required before accepting a scan.

Document programs may explicitly accept `local-promoted` completion inside an
automatic managed project. The delivery owner records each admitted slice's
exact promoted result, immutable execution basis and completed cleanup. Later
revisions preserve those receipts; aggregation requires all current obligations
and phase exits. This policy does not authorize remote publication. See the
[document delivery contract](references/document-delivery.md).

## SDLC Dispatch Observation

The private `workflow_transition.py dispatch-status --run-dir <run-dir>` command
requires the current native coordinator. It uses existing shared nonblocking
locks and writes no run state. It reports policy/native/memory limits, shared
reservations, current task states, pending admission, queued work and suggested
next actions, including initial test preparation before the TDD seal. Busy,
unknown or inconsistent observations never mean free slots.
Suggestions require the normal owner's complete current checks before effects.
See [the factory protocol](references/software-factory.md#coordinator-observation-and-refill).

In an active software factory, a sole allocated, clean, assigned attempt-zero
task can use `prelaunch-context` for a pure owner observation. Bind its returned
`context_sha256`, computed from the full private observation. Do not hash the
displayed context: normal CLI redaction removes private task bodies. The review
owner still verifies the full context and delta. A reviewed helper-only delta and explicit source-review finding are admitted by the
classifier's `capture-prelaunch-failure`; normal classification and counted
localized dispatch remain mandatory. `authorize-prelaunch-upgrade` appends an
immutable helper revision and selects a new assignment without changing the
original task state, reserving a native worker, or inventing a blocked result.
It rejects previous dispatch/claim/results, competing allocations, changed
product inputs and active runtimes. Ordinary arming and first claim follow;
only that actual claim qualifies repair completion. Completion retains its
immutable launch/session proof and rechecks it on replay. Interrupted publication
replays the exact intent, and historical readers retain the original evidence.

Deferred executions can use an explicitly approved current-contract generation
when historical authority is stale. The same issue ledger charges the attempt;
original criteria, failed evidence and suspended repairs remain. See the
[recovery contract](references/unresolved-recovery.md#explicit-current-contract-execution).
A current PASS does not explain an unknown historical cause.
Before delivery, the current-generation retention owner qualifies the exact
stopped or integrated failed workers through their original evidence and fresh
protected fingerprints. Their checkouts and capacity charges remain in place;
qualification does not rewrite their outcomes or supply acceptance.
For an exact adjacent frozen provisional UNKNOWN and later proven test diagnosis,
completed-generation evidence can authenticate parent restoration only when both
events share their original producer and the provisional event has no dispatch.
The immutable resumption retains that proof; parent repair and delivery gates
still require separate verification.

A current-authority baseline conflict may use an explicitly reviewed deterministic
union of existing Python test files. Both assertion sets and exact parent/tree
identities are retained; unsupported conflicts remain blocked before charging.
