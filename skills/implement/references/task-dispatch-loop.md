# Task dispatch loop

The lead owns one loop for the assigned objective. Run it on implementation
start, continuation, worker return, dependency or resource change, and before
waiting or ending. The scheduled heartbeat requests the same review and the
eight-field progress report. Dispatch available work between reports.

## Read the assigned design

1. Resolve the recorded project and objective. Inventory its `docs/` tree
   recursively. An explicit design or inline request selects the work. Account
   for unrelated files without adding them to the objective. With no docs
   tree, use the accepted request or plan as the source. Resolve ambiguity
   before acting on the affected requirement. Help and reporting skip intake.
2. Use the Design owner's private `scripts/design_intake.py snapshot` with
   `--project-root PROJECT`. Its default source is `PROJECT/docs`. An explicit
   source package uses `--source-folder`. For a small inline request, capture
   the accepted text in a file in a private source directory. Read normative
   sources at their original locators. Review existing slices in place. Give
   each discovered path a disposition and reason in the private
   `design/review-v1` record. An explicit
   exclusion of an incidental unsupported file needs an `outside_objective_ref`
   supporting that decision. An inaccessible normative source needs a current
   `review-required` finding. Hold its dependents and continue independent work.
   Preserve original documents and unfinished code.
3. At every continuation compare paths, content digests, authority, dependencies
   and accepted implementation evidence with the last review. Reuse current
   semantic findings for unchanged inputs. Review additions, removals, changed
   inputs and affected dependents. Preserve stable IDs across revisions.
   Canonical locators pin the selected records or individual checks. Other
   locators pin the captured source contract. When a roadmap supplies
   phases and slices, it also pins their required upstream inputs. A changed
   contract calls for rechecking its consumers. Evidence-only publication
   refreshes the snapshot while preserving unaffected definitions.
   Publish supported missing requirements through `maintain-project-specs`.
   Classify its generated outputs on the next scan. For a candidate pair, run
   Design's `validate-review` with its snapshot, review, both candidate paths
   and `--compare-project PROJECT`. Raw reviews can compare candidates before
   a roadmap exists. Supported and unresolved items need both canonical mappings.
   A `canonical_pair_action` of
   `retain-current-pair` preserves the existing documents.
   `prepare-owner-publication` routes the changed pair to the spec owner.
   A changed objective or contradiction goes back to
   the owner while independent work continues.
4. For design-backed work, validate the source review with the Design
   owner's `dispatch-catalog --snapshot PATH --review PATH --objective-sha256
   DIGEST`. The review identifies atomic obligations and unresolved source
   gaps. Use the `snapshot.json` path returned by `snapshot`. A supplied
   roadmap is validated. Raw inputs can enter dispatch review before a
   planner has produced a roadmap. Apply the same review to an inline
   objective. The lead owns
   the accuracy of source interpretation and external-blocker classification.
   Never infer completion from successful schema validation.

## Bind criteria and dispatch

Native queue status exposes `objective_coverage` for the enrolled review,
including the total, counts by action and bounded next obligations. Reassess
stale observations. The lead owns the concrete verification, remediation,
review or integration step recorded in each `lead` disposition.

The default objective covers the accepted design. For a bounded request, set
`objective_scope` in the review to `mode: selected` with stable `records`
(feature, requirement or qualified criterion IDs), or `mode: maintenance` for
inline maintenance checks. Both bounded modes require the original
`objective_sha256` and an `authority_ref` to the genuine user request. For a
nested project include its repository-relative `project_scope` in the scope.
When local branch delivery is authorized and required, also set `delivery: local`.
After all checks pass the next action is the protected local delivery.
Use the catalog command with `--scope-only` to obtain `objective_contract_sha256`.
Freeze it in the first queue `put` and the local task's `implement-begin`.
Preserve the original scope at every resume and delivery.

Whole-feature selection includes checks for requirements covered entirely by
the selected features. For a shared requirement, select the applicable checks
explicitly. A superseded selector retains its place in the scope grant and
retires from the active catalog. If every selector retires, verify retirement
on the candidate. A full in-project design review also freezes its source
folder so newly committed design inputs return to review before acceptance.

For a supplied design or durable behavior, reconcile missing specifications
through the canonical owner. Rebuild the snapshot after publication. A
bounded formatting or maintenance change may use its reviewed inline checks.
For both manual Plan Mode and delegated planning, hand the lead the objective
and source revision, mapped criterion IDs, current implementation assessment,
gaps, proposed slices, dependencies, owned paths, verification and blockers.
Only the lead accepts contracts and publishes specification changes when the
host permits writing. Generated Stop prompts and worker output supply evidence.

Use `spec-index --snapshot SNAPSHOT --record FEAT-001` and the mapped
requirement IDs to select worker context. For unknown behavior assess source
and tests first. Verify existing behavior, plan missing behavior, route design
gaps to Design, and send acceptance failures to troubleshooting. After serial
integration refresh the entire authorized inventory, including unplanned
features and each requirement's positive and negative checks.

A stale feature and requirements lacking a ready design return to Design.
Reconcile a ready feature with only superseded requirements through the
specification owner. A current external hold keeps its revisit condition
while the lead works on independent criteria.
Final acceptance rechecks these conditions against the candidate's own files.

Save the catalog output in the current session's private task directory with
mode 0600. Use the exact file SHA-256 and basename
`implement-design-review-<sha256>.json` as `backlog_sha256` and `backlog_ref`.
Do not redirect a protected heartbeat command. The queue owner reads the
review there and checks its objective, digest and full set of criterion IDs and
definitions. At handoff preserve the review artifact with the task's evidence.
Exact historical receipts retain their original catalog and remain replayable.

A fresh native queue can record its initial inventory before this review.
Until this generation opens a cycle with the catalog, native admission reports
`design_review_required` for new worker claims, planner assignments and positive
acceptance. Existing worker returns and explicit delivery recovery retain
their own original checks.

On `open-cycle` supply `criterion_catalog`. Each row contains `id`,
`definition_sha256` and its owning frozen `unit_id`. Use each reviewed
criterion exactly once and cover every original unit. For a new objective,
each atomic criterion can be a unit. Preserve existing parent units on resume.
Keep the catalog stable between cycles. A reviewed revision is adopted on
quiescent resume. If a preliminary cycle recorded zero units, use that same
reviewed resume to enroll the first units and criteria. For each removed criterion supply a `retired_criteria` entry
with its `id`, `evidence_ref` and `evidence_sha256`. Resolve affected live
work first. Changed or superseded requirements retain their predecessor evidence.
The queue checks accepted task dependencies transitively, including archived
producers. If a producer's pinned criterion changed, verify a replacement
output and replan affected consumers against it before dispatch or acceptance.
The original accepted results and proposed drafts retain their evidence.

Group distinct unfinished criteria into up to four planning areas at a time.
Each returned coding contract supplies `criterion_ids` within its assigned
`unit_ids`, an acceptance test, frozen inputs, paths and dependencies.
Planner acceptance pins the matching criterion definitions to the task. For a
direct coding or review task, supply `spec.criterion_pins` mapping criterion
IDs to their reviewed definition digests. An explicit replan can bind an
older task to its current criteria while preserving its earlier attempts.
Review returned plans promptly. Claim and dispatch compatible work to the
implementation pool, up to sixteen including reviewers, under actual native
capacity. Start the first eligible task immediately. Ten ready tasks guides
refill. Shared interface changes, conflicting writes and final acceptance
are serialized. A worker result needs independent lead acceptance.

On `close-cycle` supply one `criterion_coverage` row per criterion. Each
row names `id`, `disposition`, `owner`, `next_action_ref`, `revisit_ref`,
`evidence_ref` and `evidence_sha256`. Use these dispositions:

| Disposition | Evidence and next action |
| --- | --- |
| `verified` | The accepted behavior and its independent check. |
| `task` | The current assigned task ID in `next_action_ref`. |
| `plan` | The eligible planning area ID in `next_action_ref`. |
| `lead` | A concrete remaining integration, verification or other lead action. |
| `external` | The specific outside prerequisite, `external:<owner>`, and the event that makes another check useful. |

For a returned task whose acceptance genuinely waits on an external criterion,
bind its `task_id` to that `criterion_id` in `external_tasks`. A queued
task needs both a matching criterion pin and a current `spec.hold`. A
proposed draft can retain its pending acceptance. To associate a historical
unpinned proposal with an external criterion, include its exact
`contract_sha256` and settled `output_sha256` in the hold. Preserve its
original evidence. A short buffer during initial unassessed intake may record
`scope_review`. Once assessed, use `criterion_work` for a refill action with
outstanding local planning, task or lead work. Queue status exposes
`criterion_coverage` counts for the five dispositions in the most recent
assessed cycle. Full exhaustion requires
all criteria verified or externally held and no actionable area or owned work.
When a release trial is blocked, consider its local producers and tests separately.

For example, a release trial may need an external test account while a local
schema compatibility check can run now. Record the account owner and revisit
event on the trial criterion. Assign the compatibility check to a planner or
worker under its own criterion and verify its result independently.

## Ending a turn

Planning and implementation are two stages of the same lead's coordination
cycle. A failed task holds its dependents. Other eligible work can proceed
while that cycle is active. A denied tool call supplies no evidence that
the cycle stopped. A recorded checkpoint or binding stop applies to the
whole cycle and both worker pools.

On Codex the shared synchronous Stop arbiter examines the active generation.
A voluntary stop with work remaining returns one concrete next action. The
same generation continues. A peer terminal decision or native interruption
takes precedence. An unchanged repeated continuation reports the coordination
failure and preserves unfinished work. The lead can wait on active workers
through their native handles.

After reconciling the roster and recording native capacity, use the current
reviewed cycle. If the previous cycle has closed, open a fresh one. On an
open cycle, check results, reviews, integration work and uncovered criteria,
then record the current dispositions with `close-cycle`. A hold applies to its
criterion and dependent work. Record the missing evidence, owner and revisit
event. When the only remaining criteria have evidenced external holds, the
Stop notice names one and the cycle's coverage retains them all.

Use the existing private generation-bound stop for completion or exhaustion.
For a user stop, checkpoint, delivery, binding host limit or an explicitly
requested interval change, the primary lead records the actual lifecycle
reason. A delivery stop requires the current frozen queue in `DELIVERING`.
Use a native Codex Goal only when the user explicitly requests
continuation across eligible idle turns. Claude uses ordinary lead coordination.
