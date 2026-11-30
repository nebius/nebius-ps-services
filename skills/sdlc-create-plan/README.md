# Create Plan

Current-contract recovery uses Worktree's generation-bound plan review and
ordinary future-plan guards. Historical tasks and original checks remain frozen;
unallocated documentation may depend on the newly appended producer. This does
not change the strict append-only validator for ordinary causal corrections.

`sdlc-create-plan` is an Agentic SDLC skill. It is authored in this repository and is
installed into a Codex runtime only when `install-skills.sh` is run.

## What It Does

Create a local, locked execution plan for one admitted delivery slice. When it
spans serial application layers, the plan preserves one end-to-end slice and
expresses work as stable `TASK-*` records with dependencies, exact/prefix write
claims, conflict domains, focused validation, done criteria, and stop conditions.
Initial plans number tasks contiguously from `TASK-001`. IDs remain stable across
ordinary future replanning: verified removal of resource-free future tasks may
leave gaps, while new replacement tasks use IDs above the prior maximum. Started
definitions and retained acceptance policies stay exact. A replacement consumer
uses a new identity and requires its new producer; dummy tasks and renumbering
cannot substitute for the existing replan owner's history and resource checks.

Freeze task, common wave and final checks separately in validation-plan-v3.
Independent components can pass their wave before dependent integration exists;
the complete source criterion remains mandatory at final validation, composition
and delivery. New plans cannot reuse the historical v2 check-selection contract.

Bind prerequisites to the task that consumes them. When the frozen contract
permits separate deterministic and integration work, missing later-stage targets
or artifacts do not block independently testable tasks. Their own interfaces,
inputs and oracles must still be ready, and all final integration checks remain.

After a sealed TEST revision, ordinary future replanning creates a fresh
replacement graph while retaining started and superseded history. Replace only
eligible unallocated future work; use fresh task and criterion IDs with the
original check definitions and dependencies on fresh producers. Ordinary plans
and tasks may use `Diagnosis: none` and `Regression oracle: none`: the counted
TEST repair and pending parent obligations remain with their continuation owner.
An incident-wide oracle bound to a task would have to pass at that task's own
result HEAD. Reacquire preparation/TDD observations and acceptance at the fresh
basis, preserve candidates and evidence, and rerun every invalidated gate without
reopening the initial TDD seal.

After completed waves, a proven implementation defect creates immutable
corrective plan vN+1. The correction preserves every existing task definition
and completed digest, appends diagnosis-bound corrective tasks and waves, and
keeps the original evaluator oracle as the first regression target.

If admission rejects that candidate solely for duplicate new-task criterion IDs,
the next immutable version retains its tasks and checks. The validator's private
`--rejected-plan` input proves the original append and permits only duplicated IDs
on the new tasks to change. Prior policies, commands and task definitions remain
exact. This is structural validation only: the counted repair and normal replan
owner must still verify unchanged admitted history before accepting the version.

## Main Boundaries

- Do not commit the plan.
- Do not edit locked plans.
- Do not implement code or write tests.
- Do not expand feature scope.
- Do not split a multi-layer feature into broad layer-only work when one
  vertical slice can be planned safely.
- Do not reinterpret completed work, reuse completed tasks under a new digest,
  or reopen sealed or promoted execution.

## Primary Inputs

- One `SLICE-*` with frozen `FEAT-*` and `REQ-*` membership.
- Corresponding `REQ-*` blocks.
- Context pack.
- Current repo and feature state.

## Output

- Local plan exists with its adjacent lock marker: `SLICE-001.plan.v1.md`
  and `SLICE-001.plan.v1.md.lock`. Append `.lock` without replacing `.md`.
- Plan contains test, implementation, validation, and evaluation steps.
- Plan identifies the end-to-end slice or records why no vertical slice applies.
- Task dependencies are acyclic; concurrent writers have disjoint ownership.
  Candidate capacity and current task reservations are separate. Retain shared
  documentation and singleton-domain obligations as explicit tasks; their writer
  claims serialize when selected rather than reserving every future task early.
- Corrective versions pass `scripts/corrective_plan.py`; append-only history,
  diagnosis, regression oracle, and completed task manifest bindings are exact.
- Plan references exact feature and requirement IDs.
