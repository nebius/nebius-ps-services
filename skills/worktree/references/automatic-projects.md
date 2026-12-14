# Automatic project workspaces

Implement and SDLC use this same private lifecycle. A user starts or continues
from an original project folder; the coordinator records and manages every path.
Use separate native sessions for independent projects. Do not start a supervisor
or ask the user to invoke Worktree for ordinary workflow execution.

## Intake and discovery

On every supported named branch with committed history, including default
branches and linked checkouts, acceptance allocates an owned execution worktree
before repository writes, including initial specifications and planning artifacts.
Human staged, unstaged and untracked files remain untouched and are never copied. Keep the session's launch
directory in the original folder. Use the returned execution project for all
product work and the original folder for later continuation. Native permissions
must include the owned checkout parent, common Git directory and private home.
Never broaden native permissions from inside the product workflow.

Identity is common Git directory plus repository-relative project scope. The
registry spans Implement and SDLC in one selected native home. Equal, ancestor,
descendant and whole-repository scopes conflict; siblings may run concurrently.
Additional out-of-project write claims reserve their repository-relative paths
before the immutable plan is accepted. A conflicting shared-file claim waits
for its owner. Do not change another project's files without that claim.

Use the private intake `status --project-root <original>` for public
`status [project-folder]`. It reports objective, owning workflow, phase, worker
count, wait reason and the next original-folder command. It never creates work.
A root-folder status lists all projects. Cross-owner continuation names the
correct public workflow.

Admission precedes Git allocation. At most four objectives retain an admitted
slot in one home; later objectives queue without allocating a checkout. Capacity
is reserved atomically across all projects using each run's frozen worker,
wave and retained-worktree policy, further bounded by shared fresh native
capacity and GCM host-resource admission. Agentic SDLC defaults to 8/16/32;
Implement defaults to 4/8/16. There is no additional global four-worker ceiling.
Unknown capacity permits at most one shared worker. Coordinator,
integration and outer checkouts are separate bounded overhead. Rotate new-wave
admission after full-wave cleanup; do not stop running workers for fairness.
Typed revision reconciliation releases exactly terminated worker slots and
rotates that superseded wave's turn. Its retained checkouts still consume
physical capacity until the shared [archive owner](revision-retirement.md)
verifies their removal before a replacement wave.

The human checkout, immutable input commit, owned execution checkout and
delivery destination are distinct identities. A manually created linked
checkout remains its own owner; execution gets a new registered worktree.
Git worktrees share refs and objects, while working files, HEAD and indexes
are separate. Retain input through an owned ref even if its branch is deleted. Unsupported active schemas require a quiescent upgrade; preserve
their records, worktrees and proof. There is no legacy execution path.

## Scoped automatic admission

Allocation uses the immutable committed input recorded at acceptance. Human
working files, indexes and ignored outputs do not supply execution inputs. A
queued run retains that commit even if the human changes branches, commits or
deletes the starting branch. The input ref preserves reachability.

Coordinators may declare shared committed reads through private intake
`accept --input-dependencies <private-json>` or a quiescent input revision.
The declaration has exactly `schema: "workflow/input-dependencies-v1"`,
`base_head`, `complete: true`, and repository-relative `claims` objects with
`kind: "exact" | "prefix"` and `path`. Supplied declarations must match the
retained commit. Declared input paths crossing committed gitlinks are unsupported;
allocation never initializes submodules. Missing committed inputs require an
explicit input revision, never a copy of human working files.

The Worktree owner rechecks coordinator, registry, input and declarations under
its creation lock. Write claims still serialize overlapping workflow authors.
Changes after basis freeze require accepted, fenced replanning with quiescent
writers; immutable declaration archives preserve earlier evidence. Claim expansion
uses the execution snapshot and does not reserve human working files.

Manual `$worktree add` retains its clean-primary contract. Automatic final
promotion requires only the selected destination checkout to be clean. When the
human is on default, the owned delivery checkout can be clean while human dirt
remains untouched.

## Execution and automatic aggregation

1. Complete normal inner execution: integration checkout, frozen task waves,
   worker termination/admission, combined checks, final alignment, honest optional-UAT disposition and docs.
   Keep final evidence in the coordinator's sealed record. Promote each completed
   execution to the outer and remove its exact worker/integration resources.
2. For `run.automatic_outer=true`, do **not** release the outer lease or emit a
   manual Worktree handoff. Call private intake `aggregate-prepare --run-dir <run>`.
   This fences new writers and retains the lease as aggregation-ready.
3. Select the current human non-default branch, or an owned branch from the
   freshly resolved remote default. Detached or uncertain ownership remains
   pending. Starting-branch retirement never requires restoring that branch.
   A dirty selected human destination defers promotion without touching its files.
4. The helper freezes current aggregate plus child in a separate candidate.
   Resolve a merge conflict only in that exact candidate and through the existing
   Worktree candidate owner; preserve its journal. Never edit the aggregate.
5. Call `aggregate-validate --run-dir <run>`. It executes all frozen combined
   acceptance checks on the exact candidate. Inspect the combined diff and run
   report-only final alignment, acceptance/UAT and documentation review there.
   Do not edit candidate source during review. Bind actual child gate evidence
   separately from aggregate reviews using `aggregate-record-gates` below.
   A changed candidate cannot reuse passing evidence. If UAT was requested and its
   meaningful scope and runtime prerequisites are ready, run private intake
   `qualify --execution OBJECTIVE --stage aggregate`. Otherwise retain pending or
   not_requested disposition and continue eligible delivery. Worker dispatch stays
   fenced while the coordinator tests the aggregate. Inner UAT is not aggregate UAT.
6. Call `aggregate-finish --run-dir <run>`. Exact source/child/candidate checks
   protect promotion. The helper persists delivery proof, releases the same
   lease, removes the exact clean outer/candidate resources and releases capacity.
   Then use ordinary intake `complete`; completion independently verifies proof.
   Issue handoffs and UAT eligibility use that verified combined commit, while
   the sealed issue criteria remain bound to their original execution evidence.
7. If source advancement invalidates a candidate, repeat prepare/validate/finish.
   Persist factual drift rebuilds and revalidate each candidate. Source advancement
   is reconciliation, not a repair attempt or an independent retry ceiling.
   Classify actual failures under the shared issue policy.
   Do not use a drift retry to erase failed acceptance.
8. A proven acceptance failure uses Troubleshoot. Call private
   `aggregate-correct --run-dir <run> --execution <fresh-FEAT-ID>` after diagnosis.
   It retains the failed operation and reservation, fast-forwards the owned outer
   to the frozen combined candidate and starts a fresh execution basis.
   For Implement, run prepare-specs for that new ID before a new locked plan.
   For SDLC, route the corrective feature through its normal owning phases.
   Never edit a sealed plan, reopen its executor, or reacquire a released lease.
   Finish the corrective execution before preparing another combined candidate.

Interrupted writes replay their durable intent. A missing checkout is not proof
of delivery: only the recorded merge, acceptance receipt and exact cleanup proof
permit completion. Historical proof survives installed-helper upgrades and
removal of temporary folders. Cancellation fences dispatch; proven worker exits
release active slots, while retained trees and unresolved ownership continue to
consume capacity until their owning cleanup proves absence.
If intake stopped before acquiring a lease and the Worktree owner has removed
the exact untouched outer, cancellation reconciliation releases its project
claim and admission slot. Historical outer metadata alone does not retain them.
The reconciliation verifies path, registration, branch, manifest and coordination
record absence; it does not delete recovery work or release an execution lease.

Execution-basis and validation-plan fingerprints use the execution producer's
canonical JSON digest during current and historical checks. Aggregate operation
and review receipts retain their own serialization contract. Changed basis or
plan content still blocks acceptance; never rewrite frozen evidence to repair a
consumer mismatch.

## Delivery-target handoff

Both workflows select the human checkout's current non-default branch at delivery.
If it is on default, create a separate owned delivery branch and worktree from the
fresh remote default. Do not switch the human checkout. Detached HEAD or uncertain
ownership leaves delivery pending with the original-folder continuation command.
Observe the remote's current default before selecting or promoting a human
branch; a stale local `origin/HEAD` cannot authorize promotion to that default.
An unavailable or ambiguous remote observation leaves the candidate pending.
Creation branch and commit remain immutable provenance, never a run-long freeze.

Each destination generation retains its own producer intent. Reconcile the
workflow delta against the declared input and current destination using Git's
three-way merge, including squash-equivalent history and destination renames.
Resolve ordinary conflicts only in the candidate; contradictory requirements
need a precise decision. Combined acceptance, review, alignment, specifications
and optional-UAT disposition bind exact commit/tree, destination and runtime.

Human commits, pushes, branch switches and retirement may continue while a
candidate is prepared and tested. Reobserve before promotion; branch or HEAD
movement invalidates acceptance and rebuilds the candidate without consuming a
product repair attempt or erasing failed checks. The final ff-only checkout/index
update briefly holds the shared commit and promotion locks. Arbitrary terminal
Git operations and editor writes cannot safely race that handoff. Dirty human
work is preserved and delivery waits; never stash, reset or commit it.

Promotion intent precedes effects. Recover an interrupted effect from its exact
validated commit, destination ref and ancestry, including a later human checkout
switch or descendant commit. Resolve a completed promotion before preparing a
new candidate. Preserve uncertainty rather than repeating an effect whose outcome is
unknown. Keep every destination generation owned until exact cleanup proves its
retired checkout and ref absent. Retain the delivered default branch for review.

## Runtime versions and source repair

Admission pins an immutable catalog bundle containing helpers, instructions,
references and hook dependencies. Entrypoints resolve the registered native run
before owner execution; workers retain authenticated assignment helper bindings.
A bundle does not install or activate global native hooks.

Allocate repairs through the support-workspace owner in the owning source
repository. Claims, source provenance, exact reviewed tree and coordinator
identity bind sealing and installation. Use the supported installer:

```text
python3 -B worktree/scripts/workflow_runtime_install.py --run-dir <private-run> --operation <repair-id>
```

The installer enumerates the sealed commit's files and modes and checks source
bytes against that inventory under the repair transaction. Ignored files cannot
enter the bundle; interrupted copies restore the expected executable modes.
Allocation rechecks coordinator and authoring authority under the repair lock.
Workspace inspection children retain the original author or material-adoption
custody; the private inspection bridge accepts only read operations, while
ordinary child launches require registered workspace and output paths.

This packages a reviewed run bundle; it never overwrites global helpers. Ordinary
setup still owns bootstrap installation, hook reload and trust. Explicit
quiescent adoption journals its old/new versions and compatibility review while
preserving pause, locked plans, evidence and budgets. Helper-byte changes still
require the existing helper-revision qualification before affected execution;
version adoption cannot convert historical checks into current acceptance.
The private `adopt-runtime --run-dir <run> --candidate <json>` intake action
accepts `version`, `previous` (the current binding digest), and `review` (a
run-relative `workflow/runtime-review-v1` receipt naming the exact versions,
passed tests and compatibility). It returns `ADOPTED_REQUALIFICATION_REQUIRED`
with each retained frozen basis and its next qualification owner when needed.
When a registered owned run has no runtime binding, Implement continuation may
transfer coordinator metadata through its existing quiescent owner. SDLC public
continuation binds HQ; its [recovery owner](session-renewal.md) observes, reserves
and claims a separate coordinator before custody reconciliation and explicit
reviewed adoption. Both preserve pause, plans, budgets, inputs and policy before
allocation, lease acquisition or ordinary execution. Invalid bindings and pending
historical cooperative handoffs require their retained owner; no silent conversion.
Stopped blocked writers require canonical termination, result, candidate and
released-resource proofs; observing them never admits or defers their tasks.
Unmanaged retained executions are unsupported by this adoption action and are
rejected before publication. Workspace migration is not implemented; no migration
command is available. No old checkpoint is moved or silently rewritten to make
it eligible.
There is no silent retained-run conversion. Qualify disposable installs and fresh
native workflows separately; never resume a paused application to test rollout.

## Required final delivery message

Delivery reporting distinguishes `pending_delivery`, `reconciliation_required`,
`promotion_uncertain`, `delivered_cleanup_pending`, and `complete`. Conflict or
destination movement requires candidate reconciliation and fresh validation;
uncertain promotion requires observed Git recovery before any retry.

When local implementation finishes but automatic delivery remains pending,
include the shared response's `user_message` in the final user response. Preserve
its original project path, source branch, retained checkout, actual blocker and
owner-specific `next_action`. Status is observational; neither reporting nor a
continuation hint mutates the source or grants permission to discard dirt.

| Observed evidence | Final message |
| --- | --- |
| Outer complete, promotion not performed | Changes remain in the outer; delivery to the owner-recorded target branch is pending. |
| Validated candidate already promoted | Changes reached the owner-recorded target branch; finalization or cleanup is pending. |
| Promotion proof unavailable or inconsistent | Verification or recovery is pending; do not claim delivery or non-delivery. |
| Promotion and cleanup verified | Delivery is complete; omit the continuation command. |

For pending delivery, state that the selected delivery checkout must be clean
(the original checkout when no handoff is admitted). Name the actual destination
from owner evidence. Show **only the owning workflow's command**, using the
original project path for continuation lookup:

```text
$implement continue "<original-project-folder>"
```

or, for an SDLC objective:

```text
$sdlc-start continue "<original-project-folder>"
```

The path is optional when invoked from the original project folder. A crash after
promotion must not be described as changes still awaiting promotion. Error
responses retain their original code and blocker alongside delivery guidance.

## Final gate records

Before finish, create one owner-private JSON report per gate and target under
`<run>/aggregation/reports/`. Each report has exactly `schema` equal to
`workflow/gate-review-v2`, `gate` (`alignment`, `uat` or `docs`), `head`,
`outcome` (`passed` or `failed` for alignment/docs; the honest UAT state for
`uat`), boolean `source_read_only`, and a nonempty
bounded `evidence` list naming the actual checks and retained evidence. Use the
actual inner child head for inner reports and the exact candidate head for
aggregate reviews. All aggregate reports require `source_read_only: true`:
runtime actions still need their existing explicit authority and resource lease.
Keep source unchanged; findings return to correction.

These reports are coordinator reviews, not executed-test receipts. Cite actual
UAT targets and distinguish historical child observations from candidate tests;
never relabel inner UAT as execution against the candidate. Run the acceptance
requested by the accepted objective at a ready scope; report missing optional
prerequisites as pending without blocking eligible delivery.
The combined evaluator and executable qualification owner retain their separate
machine-produced receipts. Only a claimed UAT PASS requires the executed
aggregate-stage OBJECTIVE qualification receipt; pending and not_requested do not.

Create the private gate input with exactly `target` (the current aggregation
identity), `inner` and `aggregate` maps each containing all three gates as
`{path, sha256}` references, and `qualifications` (the applicable producer
references, empty unless the aggregate UAT report claims passed). Paths are relative
to the run and digests use the shared canonical JSON digest. Call private intake
`aggregate-record-gates --run-dir <run> --candidate <gate-input.json>`.
It validates ownership, report targets, qualification coverage and unchanged
candidate identity, then preserves an immutable receipt. An identical replay is
idempotent; changed results cannot replace it. A later failed observation may
append one separate immutable failure receipt after a passed review, retaining
the original inner references and all earlier proof. Failure takes precedence;
a new passing review cannot erase it. Failed reviews also persist and
admit the fresh `aggregate-correct` execution path. Missing, failed or changed
gates block finish. Lease release uses the actual inner references; delivery
retains the distinct aggregate checks, reviews and qualification proof through
cleanup and later installed-source upgrades.

Qualification stages keep separate receipt indexes but share trial provenance.
A failed or intervened trial at either stage requires a fresh reset and trial
before qualification can pass at the other stage.

## Working on the aggregate

The original branch may advance while projects run. Commit and publication owners
share the source mutation lock and respect pending integration reservations.
Commit-push uses its exact-head publication helper even for an already-clean
branch. Branch retirement is blocked while an admitted child still depends on it.
Publication remains an explicit separate user request; local aggregation does
not imply permission to push, open a PR, merge or delete a branch.

Git worktrees have separate working files, indexes and HEADs, but share objects,
refs and repository configuration. Pushing the aggregate publishes only commits
reachable from that branch. Unfinished child commits need a separate authorized
backup/publication policy. Keep the aggregate branch until its children deliver.

See the [portable architecture presentation](../../docs/parallel-project-workflow.html).
